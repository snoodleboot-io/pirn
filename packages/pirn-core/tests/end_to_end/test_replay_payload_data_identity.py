"""Replay serves each knot its own payload when frames are equal and data differ (PIR-884).

The engine puts every ``Ok`` value into the ``DataStore`` under its content hash,
and replay serves a knot by the output hash its lineage row recorded.  While a
payload hashed by its frame alone, two knots emitting equal-frame payloads with
different data shared one hash, so the second ``put`` overwrote the first and
replay handed both knots the same array.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, ClassVar

import numpy as np

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_request import RunRequest
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry


@dataclass(frozen=True)
class _Frame(PirnOpaqueValue):
    """One frame for both knots: equal frames are the point of the test."""

    channel: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"channel": self.channel}


class _Trace(Payload[_Frame, np.ndarray]):
    """A test payload carrying an array."""


class _Calls:
    executed: ClassVar[list[str]] = []


@KnotFactory.knot
async def _ones() -> _Trace:
    _Calls.executed.append("ones")
    return _Trace(_Frame("c0"), np.ones(4))


@KnotFactory.knot
async def _nines() -> _Trace:
    _Calls.executed.append("nines")
    return _Trace(_Frame("c0"), np.full(4, 9.0))


@KnotFactory.knot
async def _sum(x: _Trace) -> float:
    _Calls.executed.append("sum")
    return float(x.data.sum())


def _build(tapestry: Tapestry) -> None:
    ones = _ones(_config=KnotConfig(id="ones"))
    nines = _nines(_config=KnotConfig(id="nines"))
    _sum(x=ones, _config=KnotConfig(id="sum_ones"))
    _sum(x=nines, _config=KnotConfig(id="sum_nines"))


async def test_replay_serves_each_knot_its_own_payload() -> None:
    # Arrange — record.
    _Calls.executed.clear()
    with Tapestry() as recorded:
        _build(recorded)
    original = await recorded.run(RunRequest())
    rows = {row.knot_id: row for row in original.lineage}
    session = await ReplaySession.from_history(history=recorded.history, run_id=original.run_id)
    _Calls.executed.clear()

    # Act — replay against the same history and data store.
    replayed = await recorded.run(RunRequest(), replay=session)

    # Assert
    assert rows["ones"].output_hash != rows["nines"].output_hash
    assert rows["sum_ones"].parent_input_hashes != rows["sum_nines"].parent_input_hashes
    assert _Calls.executed == []
    np.testing.assert_array_equal(replayed.outputs["ones"].data, np.ones(4))
    np.testing.assert_array_equal(replayed.outputs["nines"].data, np.full(4, 9.0))
    assert replayed.outputs["sum_ones"] == 4.0
    assert replayed.outputs["sum_nines"] == 36.0
