"""No emitter sends a ``CredentialRef``'s secret anywhere (PIR-888).

Before the fix, ``LogEmitter(with_payload=True)``, ``KafkaEmitter``,
``ValKeyEmitter`` and ``WebhookEmitter`` serialised each record with
``model_dump_json()``, whose inference expands a frozen dataclass in an ``Any``
field field by field — the raw secret went to the log, the topic, the channel
or the HTTP body. They now send the ``RunRecordJson`` audit view.
``OpenTelemetryEmitter`` never serialised the outputs, but it wrote a status
``extra`` value as ``str(value)`` — safe for ``CredentialRef`` only because of
its redacted ``repr``; a plain opaque dataclass's ``repr`` shows every field.
It now writes the encoded audit view too.

The bug was never specific to credentials: every opaque value's
audit-excluded fields leaked (pirn-health's ``ClinicalRecord.patient_id``).
``HiddenRecord`` stands in for those, since core cannot import pirn-health.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import pytest
from pydantic import BaseModel

from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.emitters.emitter import Emitter
from pirn.emitters.kafka_emitter import KafkaEmitter
from pirn.emitters.log_emitter import LogEmitter
from pirn.emitters.open_telemetry_emitter import OpenTelemetryEmitter
from pirn.emitters.valkey_emitter import ValKeyEmitter
from pirn.emitters.webhook_emitter import WebhookEmitter
from pirn.security.credential_ref import CredentialRef
from tests.unit.emitters.emitter_records import EmitterRecords

SECRET = "sk-PIR888-emitter-sentinel-3f9c"
CREDENTIAL_TAG = "pirn.security.credential_ref.CredentialRef"


class AnyHolder(BaseModel):
    anything: Any = None


@dataclass
class Box:
    cred: Any


PATIENT_ID = "MRN-PIR888-4471"


@dataclass(frozen=True)
class HiddenRecord(PirnOpaqueValue):
    """An opaque record whose audit view drops an identifier, like ``ClinicalRecord``."""

    patient_id: str
    code: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"code": self.code}


class Sink:
    """Collects every string an emitter hands to its transport."""

    def __init__(self) -> None:
        self.sent: list[str] = []

    def text(self) -> str:
        return "\n".join(self.sent)


class FakeHttpClient(Sink):
    async def post(self, url: str, *, content: str, headers: dict[str, str]) -> None:
        self.sent.append(f"{url} {content} {headers}")


class FakeProducer(Sink):
    async def send_and_wait(self, topic: str, payload: bytes, key: bytes | None = None) -> None:
        self.sent.append(f"{topic} {payload.decode('utf-8')} {key!r}")


class FakePublisher(Sink):
    async def publish(self, channel: str, message: str) -> None:
        self.sent.append(f"{channel} {message}")


class FakeSpan:
    def __init__(self, sink: Sink, name: str) -> None:
        self._sink = sink
        sink.sent.append(name)

    def set_attribute(self, key: str, value: object) -> None:
        self._sink.sent.append(f"{key}={value}")

    def set_status(self, status: object) -> None:
        self._sink.sent.append(f"status={status}")

    def end(self, end_time: int | None = None) -> None:
        self._sink.sent.append("end")


class FakeTracer(Sink):
    def start_span(self, name: str, start_time: int | None = None) -> FakeSpan:
        return FakeSpan(self, name)


class CapturingHandler(logging.Handler):
    """Formats each record *and* its structured extras, as a JSON log shipper would."""

    def __init__(self, sink: Sink) -> None:
        super().__init__()
        self._sink = sink

    def emit(self, record: logging.LogRecord) -> None:
        extras = {k: v for k, v in record.__dict__.items() if k.startswith("pirn_")}
        self._sink.sent.append(record.getMessage())
        self._sink.sent.append(json.dumps(extras, default=repr))


class ListHandler(logging.Handler):
    """Keeps the raw records, extras and all."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


def leaky_outputs() -> dict[str, Any]:
    return {
        "direct": CredentialRef(SECRET),
        "in_any_model": AnyHolder(anything=CredentialRef(SECRET)),
        "in_dataclass": Box(cred=CredentialRef(SECRET)),
        "nested": {"a": [CredentialRef(SECRET), (CredentialRef(SECRET),)]},
    }


def build(kind: str) -> tuple[Emitter, Sink]:
    if kind == "log":
        sink = Sink()
        logger = logging.getLogger(f"pirn.tests.pir888.{id(sink)}")
        logger.propagate = False
        logger.setLevel(logging.INFO)
        logger.addHandler(CapturingHandler(sink))
        return LogEmitter(logger=logger, with_payload=True), sink
    if kind == "kafka":
        producer = FakeProducer()
        return KafkaEmitter(producer=producer, topic="pirn"), producer
    if kind == "valkey":
        publisher = FakePublisher()
        return ValKeyEmitter(client=publisher), publisher
    if kind == "webhook":
        client = FakeHttpClient()
        emitter = WebhookEmitter(
            client=client,
            url_status="https://hooks.example/status",
            url_lineage="https://hooks.example/lineage",
            url_result="https://hooks.example/result",
        )
        return emitter, client
    tracer = FakeTracer()
    return OpenTelemetryEmitter(tracer=tracer), tracer


@pytest.mark.parametrize("kind", ["log", "kafka", "valkey", "webhook", "otel"])
async def test_no_emitter_sends_a_credential_secret(kind: str) -> None:
    emitter, sink = build(kind)

    await emitter.on_status(
        EmitterRecords.status_event(extra={"kind": "llm", "token": CredentialRef(SECRET)})
    )
    await emitter.on_lineage(EmitterRecords.lineage(extra={"cred": CredentialRef(SECRET)}))
    await emitter.on_run_result(EmitterRecords.run_result(leaky_outputs()))

    sent = sink.text()
    assert sent, f"{kind} emitted nothing, so the check below would be vacuous"
    assert SECRET not in sent


@pytest.mark.parametrize("kind", ["log", "kafka", "valkey", "webhook", "otel"])
async def test_no_emitter_sends_any_opaque_values_hidden_fields(kind: str) -> None:
    """Every opaque type, not only CredentialRef: the audit view is what goes out."""
    emitter, sink = build(kind)
    record = HiddenRecord(patient_id=PATIENT_ID, code="LOINC-1234")

    await emitter.on_status(EmitterRecords.status_event(extra={"kind": "llm", "record": record}))
    await emitter.on_lineage(EmitterRecords.lineage(extra={"record": record}))
    await emitter.on_run_result(
        EmitterRecords.run_result({"record": record, "boxed": Box(cred=record)})
    )

    sent = sink.text()
    assert "LOINC-1234" in sent, f"{kind} did not send the record's audit view"
    assert PATIENT_ID not in sent


@pytest.mark.parametrize("kind", ["log", "kafka", "valkey", "webhook"])
async def test_json_emitters_send_the_credential_audit_view(kind: str) -> None:
    emitter, sink = build(kind)

    await emitter.on_lineage(EmitterRecords.lineage(extra={"cred": CredentialRef(SECRET)}))

    assert CREDENTIAL_TAG in sink.text()
    assert "<CredentialRef:redacted>" in sink.text()


@pytest.mark.parametrize("kind", ["log", "kafka", "valkey", "webhook"])
async def test_json_emitters_send_outputs_as_hashes_not_values(kind: str) -> None:
    """``RunResult.outputs`` serialises as output hashes (PIR-904): no value goes out."""
    emitter, sink = build(kind)

    await emitter.on_run_result(EmitterRecords.run_result({"direct": CredentialRef(SECRET)}))

    assert "__pirn_output_hashes__" in sink.text()
    assert CREDENTIAL_TAG not in sink.text()


async def test_log_emitter_extra_is_the_audit_view_not_the_live_value() -> None:
    logger = logging.getLogger("pirn.tests.pir888.extra")
    logger.propagate = False
    handler = ListHandler()
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)

    await LogEmitter(logger=logger).on_status(
        EmitterRecords.status_event(extra={"kind": "llm", "token": CredentialRef(SECRET)})
    )

    extra = handler.records[0].__dict__["pirn_extra"]
    assert extra["kind"] == "llm"
    assert extra["token"] == {"__pirn_audit__": CREDENTIAL_TAG, "view": "<CredentialRef:redacted>"}
