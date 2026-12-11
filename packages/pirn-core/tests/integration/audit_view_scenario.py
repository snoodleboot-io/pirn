"""Shared scenario: a run whose outputs have no JSON form, recorded and read back.

Used by the backend conformance suite (in-memory with ``round_trip``, SQLite,
DuckDB) and by the real-Postgres suite, so every ``RunHistory`` is held to the
same PIR-878 contract:

* the read-back ``RunResult`` has the same lineage hashes as the live one;
* its ``outputs`` are the ``RunRecordJson`` audit view — ``__pirn_audit__`` for
  an opaque value, ``__bytes_b64__`` for bytes, ``__pirn_value__`` for anything
  else — never the live values;
* ``KnotDiff.compare_runs`` sees no change between the live and read-back run;
* a ``ReplaySession`` built from the read-back history serves the **typed**
  values, from the ``DataStore``.

Core cannot import ``pirn_agents``, so the opaque value is a core-only
``Payload`` test double rather than ``ConversationPayload``.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.knot_diff import KnotDiff
from pirn.recording.replay_session import ReplaySession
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
        # outputs is the audit view, never the live values.
        assert back.outputs["payload"] == {
            "__pirn_audit__": AuditViewScenario.payload_tag,
            "view": {"label": "frame-2"},
        }
        assert back.outputs["raw"] == {
            "__bytes_b64__": base64.b64encode(bytes([0xFF, 0xFE, 2])).decode("ascii")
        }
        assert back.outputs["x"] == 2
        if with_array:
            array = live.outputs["array"]
            assert back.outputs["array"] == {
                "__pirn_value__": "numpy.ndarray",
                "shape": [2, 3],
                "dtype": str(array.dtype),
            }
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
