"""Shared scenario: a ``CredentialRef``'s secret never reaches anything pirn writes.

PIR-888. Real pipelines carry one ``CredentialRef`` — with a unique sentinel
secret — through every placement that used to leak:

* a run **input** (a ``Parameter``) and a knot **output** that returns it;
* inside a pydantic model's ``Any`` field, and a model's typed field;
* inside a plain dataclass, and in nested lists/tuples/dicts;
* as a knot's literal **config value** (``token=CredentialRef(...)``);
* in an ad hoc ``StatusEvent.extra`` a knot emits (``EmitterFanout.emit_status``);
* in ``KnotLineage.extra``, recorded directly (only the engine sets ``extra``).

The run goes to a history, a tapestry store and every emitter at once; the
caller then greps every byte those produced — database files, query dumps,
emitted messages, captured log records, the explorer HTML — for the sentinel.

The ``DataStore`` is deliberately *not* scanned: it keeps the real values so
replay can serve them (signed, see ``docs/guides/backends.md``), and a
``CredentialRef`` output is one of them.
"""

from __future__ import annotations

import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict

from pirn.backends.base.run_history import RunHistory
from pirn.backends.base.tapestry_store import TapestryStore
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.emitters.emitter import Emitter
from pirn.emitters.kafka_emitter import KafkaEmitter
from pirn.emitters.log_emitter import LogEmitter
from pirn.emitters.open_telemetry_emitter import OpenTelemetryEmitter
from pirn.emitters.valkey_emitter import ValKeyEmitter
from pirn.emitters.webhook_emitter import WebhookEmitter
from pirn.engine.emitter_fanout import EmitterFanout
from pirn.managers.knot_state import KnotState
from pirn.managers.status_event import StatusEvent
from pirn.security.credential_ref import CredentialRef
from pirn.tapestry import Tapestry


class AnyHolder(BaseModel):
    """A user model with an open field."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    anything: Any = None


class TypedHolder(BaseModel):
    """A user model whose field is typed ``CredentialRef``."""

    cred: CredentialRef


@dataclass
class Box:
    """A plain dataclass carrying a credential."""

    cred: Any


@KnotFactory.knot
async def _echo(cred: CredentialRef) -> CredentialRef:
    return cred


@KnotFactory.knot
async def _in_any_model(cred: CredentialRef) -> AnyHolder:
    return AnyHolder(anything=cred)


@KnotFactory.knot
async def _in_typed_model(cred: CredentialRef) -> TypedHolder:
    return TypedHolder(cred=cred)


@KnotFactory.knot
async def _in_dataclass(cred: CredentialRef) -> Box:
    return Box(cred=cred)


@KnotFactory.knot
async def _nested(cred: CredentialRef) -> dict[str, Any]:
    return {"a": [cred, (cred,)], "b": {"c": cred}, "plain": 1}


@KnotFactory.knot
async def _configured(x: int, token: CredentialRef) -> int:
    return x + len(token.reveal())


@KnotFactory.knot
async def _announce(cred: CredentialRef) -> int:
    run_id = Tapestry.current_run_id()
    assert run_id is not None
    await EmitterFanout.emit_status(
        StatusEvent(
            run_id=run_id,
            knot_id="announce",
            state=KnotState.SUCCEEDED,
            extra={"kind": "tool", "token": cred, "nested": [Box(cred=cred)]},
        )
    )
    return 1


class Capture:
    """Every string an emitter or logger handed onward."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def text(self) -> str:
        return "\n".join(self.sent)


class FakeHttpClient:
    def __init__(self, capture: Capture) -> None:
        self._capture = capture

    async def post(self, url: str, *, content: str, headers: dict[str, str]) -> None:
        self._capture.sent.append(f"POST {url} {headers} {content}")


class FakeProducer:
    def __init__(self, capture: Capture) -> None:
        self._capture = capture

    async def send_and_wait(self, topic: str, payload: bytes, key: bytes | None = None) -> None:
        self._capture.sent.append(f"KAFKA {topic} {key!r} {payload.decode('utf-8')}")


class FakePublisher:
    def __init__(self, capture: Capture) -> None:
        self._capture = capture

    async def publish(self, channel: str, message: str) -> None:
        self._capture.sent.append(f"VALKEY {channel} {message}")


class FakeSpan:
    def __init__(self, capture: Capture, name: str) -> None:
        self._capture = capture
        capture.sent.append(f"SPAN {name}")

    def set_attribute(self, key: str, value: object) -> None:
        self._capture.sent.append(f"ATTR {key}={value}")

    def set_status(self, status: object) -> None:
        self._capture.sent.append(f"STATUS {status}")

    def end(self, end_time: int | None = None) -> None:
        self._capture.sent.append("END")


class FakeTracer:
    def __init__(self, capture: Capture) -> None:
        self._capture = capture

    def start_span(self, name: str, start_time: int | None = None) -> FakeSpan:
        return FakeSpan(self._capture, name)


class CapturingHandler(logging.Handler):
    """Formats each record and its ``pirn_*`` extras, as a JSON log shipper would."""

    def __init__(self, capture: Capture) -> None:
        super().__init__(level=logging.DEBUG)
        self._capture = capture
        self.setFormatter(logging.Formatter("%(levelname)s %(name)s %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        extras = {k: v for k, v in record.__dict__.items() if k.startswith("pirn_")}
        self._capture.sent.append(self.format(record))
        self._capture.sent.append(json.dumps(extras, default=repr))


class CredentialLeakScenario:
    """Run the pipelines and collect everything they emitted."""

    #: One sentinel per test session; nothing else in the suite contains it.
    secret = f"sk-PIR888-{uuid.uuid4().hex}"

    @staticmethod
    def emitters(capture: Capture) -> list[Emitter]:
        """Every emitter pirn-core ships, each writing into ``capture``."""
        logger = logging.getLogger(f"pirn.tests.pir888.{uuid.uuid4().hex}")
        logger.setLevel(logging.DEBUG)
        logger.addHandler(CapturingHandler(capture))
        return [
            LogEmitter(logger=logger, with_payload=True),
            KafkaEmitter(producer=FakeProducer(capture), topic="pirn"),
            ValKeyEmitter(client=FakePublisher(capture)),
            WebhookEmitter(
                client=FakeHttpClient(capture),
                url_status="https://hooks.example/status",
                url_lineage="https://hooks.example/lineage",
                url_result="https://hooks.example/result",
            ),
            OpenTelemetryEmitter(tracer=FakeTracer(capture)),
        ]

    @staticmethod
    def build(
        history: RunHistory, store: TapestryStore | None, emitters: list[Emitter]
    ) -> Tapestry:
        secret = CredentialLeakScenario.secret
        with Tapestry(history=history, store=store, emitters=emitters) as tapestry:
            cred = Parameter("cred", CredentialRef, _config=KnotConfig(id="cred"))
            x = Parameter("x", int, _config=KnotConfig(id="x"))
            _echo(cred=cred, _config=KnotConfig(id="echo"))
            _in_any_model(cred=cred, _config=KnotConfig(id="in_any_model"))
            _in_typed_model(cred=cred, _config=KnotConfig(id="in_typed_model"))
            _in_dataclass(cred=cred, _config=KnotConfig(id="in_dataclass"))
            _nested(cred=cred, _config=KnotConfig(id="nested"))
            _configured(x=x, token=CredentialRef(secret), _config=KnotConfig(id="configured"))
            _announce(cred=cred, _config=KnotConfig(id="announce"))
        return tapestry

    @staticmethod
    async def run(
        history: RunHistory, store: TapestryStore | None = None, capture: Capture | None = None
    ) -> RunResult:
        """Run the pipelines once and record a lineage row with a credential in ``extra``."""
        capture = Capture() if capture is None else capture
        tapestry = CredentialLeakScenario.build(
            history, store, CredentialLeakScenario.emitters(capture)
        )
        live = await tapestry.run(
            RunRequest(parameters={"cred": CredentialRef(CredentialLeakScenario.secret), "x": 1})
        )
        assert live.succeeded, live.exceptions
        # The live result holds the real values; that is the point of it.
        assert isinstance(live.outputs["echo"], CredentialRef)
        assert live.outputs["echo"].reveal() == CredentialLeakScenario.secret
        await CredentialLeakScenario.record_lineage_extra(history)
        return live

    @staticmethod
    async def record_lineage_extra(history: RunHistory) -> None:
        now = datetime.now(UTC)
        row = KnotLineage(
            run_id="pir888-extra",
            knot_id="extra",
            knot_class="tests.Extra",
            knot_config_hash="c",
            output_hash="sha256:extra",
            outcome="ok",
            dispatcher="LocalDispatcher",
            started_at=now,
            finished_at=now,
            extra={"cred": CredentialRef(CredentialLeakScenario.secret), "n": 1},
        )
        await history.record_run(
            RunResult(
                run_id="pir888-extra",
                terminals_requested=["extra"],
                outputs={"extra": Box(cred=CredentialRef(CredentialLeakScenario.secret))},
                lineage=[row],
                started_at=now,
                finished_at=now,
                dispatcher="LocalDispatcher",
            )
        )

    @staticmethod
    async def read_back(history: RunHistory, run_id: str) -> str:
        """Everything the history hands back for the two runs, as text."""
        parts: list[str] = []
        for rid in (run_id, "pir888-extra"):
            back = await history.get_run(rid)
            assert back is not None, rid
            parts.extend([back.model_dump_json(), repr(back)])
        rows = await history.query_lineage_by_knot_id("extra")
        assert rows, "the lineage-extra row was not recorded"
        parts.extend(row.model_dump_json() for row in rows)
        return "\n".join(parts)

    @staticmethod
    def assert_absent(where: str, text: str | bytes) -> None:
        needle: str | bytes = (
            CredentialLeakScenario.secret.encode("utf-8")
            if isinstance(text, bytes)
            else CredentialLeakScenario.secret
        )
        assert text, f"{where}: nothing was produced, so the check would be vacuous"
        assert needle not in text, f"{where} holds the CredentialRef secret"
