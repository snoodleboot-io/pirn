"""Shared scenario: a run whose outputs have no JSON form, recorded and read back.

Used by the backend conformance suite (in-memory with ``round_trip``, SQLite,
DuckDB) and by the real-Postgres suite, so every ``RunHistory`` is held to the
same PIR-878 contract:

* the read-back ``RunResult`` has the same lineage hashes as the live one;
* its ``outputs`` are the live run's output hashes, never values (PIR-904):
  reading one raises ``OutputNotRetainedError`` until the ``DataStore`` is
  attached with ``reading_values_from``, which then serves the typed value;
* open fields (``KnotLineage.extra``) are the ``RunRecordJson`` audit view —
  ``__pirn_audit__`` for an opaque value, ``__pirn_value__`` for anything else;
* ``KnotDiff.compare_runs`` sees no change between the live and read-back run;
* a ``ReplaySession`` built from the read-back history serves the **typed**
  values, from the ``DataStore``.

Core cannot import ``pirn_agents``, so the opaque value is a core-only
``Payload`` test double rather than ``ConversationPayload``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import pytest
from pydantic import BaseModel, ConfigDict

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.exceptions.output_not_retained_error import OutputNotRetainedError
from pirn.knot_diff import KnotDiff
from pirn.recording.replay_session import ReplaySession
from pirn.security.credential_ref import CredentialRef
from pirn.tapestry import Tapestry


@dataclass(frozen=True)
class AuditFrame(PirnOpaqueValue):
    """Opaque metadata whose audit view is a flat dict — and a dataclass, so the
    opaque rule has to win over the dataclass rule."""

    label: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"label": self.label}


class LiveState:
    """Stands in for a payload's non-JSON data (a client, a model, a frame)."""

    def __init__(self, count: int) -> None:
        self.count = count


class AuditPayload(Payload[AuditFrame, LiveState]):
    """A core-only ``Payload`` with no JSON form of its own."""


@KnotFactory.knot
async def _make_payload(x: int) -> AuditPayload:
    return AuditPayload(AuditFrame(label=f"frame-{x}"), LiveState(count=x))


@KnotFactory.knot
async def _make_raw(x: int) -> bytes:
    # Not UTF-8: pydantic's model_dump_json used to fail on exactly this.
    return bytes([0xFF, 0xFE, x])


@KnotFactory.knot
async def _make_array(x: int) -> Any:
    import numpy as np

    return np.arange(x * 3).reshape(x, 3)


class SecretHolder(BaseModel):
    """A user model with an open field — where pydantic used to expand a CredentialRef."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    anything: Any = None


@dataclass
class SecretBox:
    """A plain dataclass carrying a credential."""

    cred: Any


class AuditViewScenario:
    """Record one run with non-JSON outputs and check its read-back contract."""

    payload_tag = f"{AuditPayload.__module__}.{AuditPayload.__qualname__}"

    @staticmethod
    def build(history: RunHistory, data_store: DataStore, *, with_array: bool) -> Tapestry:
        with Tapestry(history=history, data_store=data_store) as tapestry:
            x = Parameter("x", int, _config=KnotConfig(id="x"))
            _make_payload(x=x, _config=KnotConfig(id="payload"))
            _make_raw(x=x, _config=KnotConfig(id="raw"))
            if with_array:
                _make_array(x=x, _config=KnotConfig(id="array"))
        return tapestry

    @staticmethod
    async def record_and_check(
        history: RunHistory, data_store: DataStore, *, with_array: bool = False
    ) -> tuple[RunResult, RunResult]:
        """Run the scenario, assert the read-back contract, return (live, replayed)."""
        tapestry = AuditViewScenario.build(history, data_store, with_array=with_array)
        live = await tapestry.run(RunRequest(parameters={"x": 2}))
        assert live.succeeded, live.exceptions

        back = await history.get_run(live.run_id)
        assert back is not None

        # Lineage survives the round trip exactly.
        assert {row.knot_id: row.output_hash for row in back.lineage} == {
            row.knot_id: row.output_hash for row in live.lineage
        }
        # outputs keeps the output hashes, never the live values (PIR-904).
        assert back.outputs.output_hashes == live.outputs.output_hashes
        with pytest.raises(OutputNotRetainedError):
            back.outputs["payload"]
        typed = back.reading_values_from(data_store).outputs
        payload_back = typed["payload"]
        assert isinstance(payload_back, AuditPayload)
        assert payload_back.metadata == AuditFrame(label="frame-2")
        assert typed["raw"] == bytes([0xFF, 0xFE, 2])
        assert typed["x"] == 2
        if with_array:
            assert (typed["array"] == live.outputs["array"]).all()
        written = json.dumps(back.model_dump(mode="json"))
        assert "frame-2" not in written
        # A diff by lineage sees nothing different.
        assert [diff for diff in KnotDiff.compare_runs(live, back) if diff.changed] == []

        # Replay from the read-back history serves typed values from the store.
        session = await ReplaySession.from_history(history=history, run_id=live.run_id)
        replay_tapestry = AuditViewScenario.build(history, data_store, with_array=with_array)
        replayed = await replay_tapestry.run(RunRequest(parameters={"x": 2}), replay=session)
        assert replayed.succeeded, replayed.exceptions
        payload = replayed.outputs["payload"]
        assert isinstance(payload, AuditPayload)
        assert payload.metadata == AuditFrame(label="frame-2")
        assert payload.data.count == 2
        assert replayed.outputs["raw"] == bytes([0xFF, 0xFE, 2])
        if with_array:
            assert (replayed.outputs["array"] == live.outputs["array"]).all()
        return live, replayed

    secret = "sk-live-PIR888-never-on-disk"

    @staticmethod
    async def record_awkward_and_read_back(history: RunHistory) -> None:
        """Record values that used to fail or poison a row, and read them back.

        A NUL (Postgres ``JSONB`` refused the row), an int too wide to parse back,
        a lone surrogate (recorded, then ``get_run`` raised), and a
        ``CredentialRef`` directly, in a model and in a dataclass (its secret
        used to be written in plaintext, PIR-888).
        """
        secret = AuditViewScenario.secret
        now = datetime.now(UTC)
        row = KnotLineage(
            run_id="awkward-run",
            knot_id="awkward",
            knot_class="tests.Awkward",
            knot_config_hash="c",
            output_hash="sha256:awkward",
            outcome="ok",
            dispatcher="LocalDispatcher",
            started_at=now,
            finished_at=now,
            extra={
                "cred": CredentialRef(secret),
                "note": "n\x00ul",
                "nul": "a\x00b",
                "wide": 10**5000,
                "surrogate": "x\ud800y",
                "in_model": SecretHolder(anything=CredentialRef(secret)),
                "in_dataclass": SecretBox(cred=CredentialRef(secret)),
            },
        )
        await history.record_run(
            RunResult(
                run_id="awkward-run",
                terminals_requested=["awkward"],
                outputs={"cred": CredentialRef(secret)},
                lineage=[row],
                started_at=now,
                finished_at=now,
                dispatcher="LocalDispatcher",
            )
        )

        back = await history.get_run("awkward-run")
        assert back is not None
        rows = await history.query_lineage_by_knot_id("awkward")
        assert [r.output_hash for r in rows] == ["sha256:awkward"]
        extra = rows[0].extra
        assert extra["note"] == "n\\u0000ul"
        assert extra["nul"] == "a\\u0000b"
        assert extra["wide"] == {
            "__pirn_value__": "builtins.int",
            "bits": (10**5000).bit_length(),
        }
        assert extra["surrogate"] == "x\\ud800y"
        assert extra["cred"]["__pirn_audit__"] == "pirn.security.credential_ref.CredentialRef"
        # An output recorded without a hash keeps its key, and its value is gone.
        assert "cred" in back.outputs
        with pytest.raises(OutputNotRetainedError):
            back.outputs["cred"]
        written = json.dumps(back.model_dump(mode="json")) + json.dumps(
            [r.model_dump(mode="json") for r in rows]
        )
        assert secret not in written
