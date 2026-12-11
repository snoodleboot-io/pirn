"""A knot that mutates its input and returns it gets a hash of its own (PIR-886 review).

``b(d): d["x"].append(2); return d`` is the common pandas idiom. The object ``b``
returns is the very object ``a`` produced, so an identity-keyed cache that served
outputs would give ``b`` its parent's hash: ``b``'s mutated value would overwrite
``a``'s entry in a durable ``DataStore``, every read by ``a``'s hash would get the
mutated value, and replay of ``b`` would fail. Outputs are therefore always hashed
fresh; only consumers read the cache.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_request import RunRequest
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry


@dataclass(frozen=True)
class _Frame(PirnOpaqueValue):
    name: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"name": self.name}


class _Trace(Payload[_Frame, np.ndarray]):
    """A test payload carrying an array."""


@KnotFactory.knot
async def _make_dict() -> Any:
    return {"x": [1]}


@KnotFactory.knot
async def _append_in_place(d: Any) -> Any:
    d["x"].append(2)
    return d


@KnotFactory.knot
async def _make_trace() -> Any:
    return _Trace(_Frame("t"), np.zeros(4))


@KnotFactory.knot
async def _overwrite_in_place(p: Any) -> Any:
    p.data[0] = 99.0
    return p


@pytest.fixture
def disk_store(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> LocalDiskDataStore:
    monkeypatch.setenv("PIRN_ALLOW_UNSIGNED", "1")
    return LocalDiskDataStore(tmp_path, allow_unsigned=True)


async def test_a_mutated_and_returned_input_keeps_its_parent_value_addressable(
    disk_store: LocalDiskDataStore,
) -> None:
    # Arrange
    with Tapestry(data_store=disk_store) as tapestry:
        made = _make_dict(_config=KnotConfig(id="a"))
        _append_in_place(d=made, _config=KnotConfig(id="b"))

    # Act
    original = await tapestry.run(RunRequest())

    # Assert — b has its own hash, and a's hash still reads a's value.
    rows = {row.knot_id: row for row in original.lineage}
    a_hash, b_hash = rows["a"].output_hash, rows["b"].output_hash
    assert a_hash is not None and b_hash is not None
    assert a_hash != b_hash
    assert rows["b"].parent_input_hashes == {"d": a_hash}
    assert await disk_store.get(a_hash) == {"x": [1]}
    assert await disk_store.get(b_hash) == {"x": [1, 2]}


async def test_a_mutated_and_returned_input_replays(disk_store: LocalDiskDataStore) -> None:
    # Arrange
    with Tapestry(data_store=disk_store) as tapestry:
        made = _make_dict(_config=KnotConfig(id="a"))
        _append_in_place(d=made, _config=KnotConfig(id="b"))
    original = await tapestry.run(RunRequest())
    session = await ReplaySession.from_history(history=tapestry.history, run_id=original.run_id)

    # Act
    replayed = await tapestry.run(RunRequest(), replay=session)

    # Assert
    assert replayed.outputs["a"] == {"x": [1]}
    assert replayed.outputs["b"] == {"x": [1, 2]}


async def test_a_payload_mutated_and_returned_is_rehashed(disk_store: LocalDiskDataStore) -> None:
    # Arrange — the payload's data digest was cached when it was a's output.
    with Tapestry(data_store=disk_store) as tapestry:
        made = _make_trace(_config=KnotConfig(id="a"))
        _overwrite_in_place(p=made, _config=KnotConfig(id="b"))

    # Act
    result = await tapestry.run(RunRequest())

    # Assert
    rows = {row.knot_id: row for row in result.lineage}
    a_hash, b_hash = rows["a"].output_hash, rows["b"].output_hash
    assert a_hash is not None and b_hash is not None
    assert a_hash != b_hash
    stored_a = await disk_store.get(a_hash)
    np.testing.assert_array_equal(stored_a.data, np.zeros(4))
