"""A run releases intermediate values once consumed and stored (PIR-904)."""

from __future__ import annotations

import gc
import pickle
import weakref
from typing import Any

import pytest

from pirn.backends.base.data_store import DataStore
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.exceptions.output_not_retained_error import OutputNotRetainedError
from pirn.tapestry import Tapestry


class _Blob:
    """A weak-referenceable value, so a test can see whether anything holds it."""

    def __init__(self, n: int) -> None:
        self.n = n

    def __eq__(self, other: object) -> bool:
        return isinstance(other, _Blob) and other.n == self.n

    def __hash__(self) -> int:
        return self.n

    def __pirn_canonical__(self) -> dict[str, int]:
        return {"blob": self.n}


class _PicklingStore(DataStore):
    """Keeps pickled bytes only, like a durable store: it never pins a live value."""

    def __init__(self) -> None:
        self.data: dict[str, bytes] = {}

    async def put(self, content_hash: str, value: Any) -> bool:
        self.data[content_hash] = pickle.dumps(value)
        return True

    async def get(self, content_hash: str) -> Any:
        return pickle.loads(self.data[content_hash])

    async def has(self, content_hash: str) -> bool:
        return content_hash in self.data

    async def scrub(self, content_hash: str) -> None:
        self.data.pop(content_hash, None)


_alive: dict[int, weakref.ref[_Blob]] = {}
_seen_alive: dict[int, list[int]] = {}


@KnotFactory.knot
async def _make(seed: int) -> Any:
    blob = _Blob(seed)
    _alive[seed] = weakref.ref(blob)
    return blob


@KnotFactory.knot
async def _step(a: Any) -> Any:
    gc.collect()
    _seen_alive[a.n + 1] = sorted(n for n, ref in _alive.items() if ref() is not None)
    blob = _Blob(a.n + 1)
    _alive[blob.n] = weakref.ref(blob)
    return blob


def _chain(length: int, retention: ValueRetentionMode, store: DataStore) -> Tapestry:
    with Tapestry(data_store=store) as tapestry:
        prev = _make(
            seed=Parameter("seed", int, _config=KnotConfig(id="p")),
            _config=KnotConfig(id="s0", value_retention=retention),
        )
        for i in range(1, length):
            prev = _step(a=prev, _config=KnotConfig(id=f"s{i}", value_retention=retention))
    return tapestry


@pytest.fixture(autouse=True)
def _reset() -> None:
    _alive.clear()
    _seen_alive.clear()


async def test_an_intermediate_is_released_once_its_child_has_it() -> None:
    store = _PicklingStore()
    result = await _chain(6, ValueRetentionMode.STORE, store).run(
        RunRequest(parameters={"seed": 0})
    )
    assert result.succeeded
    # When s_i runs, only its own input (s_{i-1}) is alive: everything older
    # was released as soon as its one child had it.
    for produced in range(2, 6):
        assert _seen_alive[produced] == [produced - 1]
    # Read-through: intermediates come back from the store, terminals are held.
    assert result.outputs.is_held("s5")
    assert not result.outputs.is_held("s2")
    assert result.outputs["s2"] == _Blob(2)
    assert [k for k in result.outputs if k != "p"] == [f"s{i}" for i in range(6)]
    assert result.outputs.hash_of("s2") == next(
        row.output_hash for row in result.lineage if row.knot_id == "s2"
    )


async def test_a_value_the_store_does_not_hold_is_never_released() -> None:
    store = _PicklingStore()
    result = await _chain(4, ValueRetentionMode.RECOMPUTE, store).run(
        RunRequest(parameters={"seed": 0})
    )
    assert _seen_alive[3] == [0, 1, 2]
    assert result.outputs.is_held("s1")
    assert result.outputs["s1"] == _Blob(1)


async def test_a_value_the_store_lost_raises_naming_the_knot() -> None:
    store = _PicklingStore()
    result = await _chain(3, ValueRetentionMode.STORE, store).run(
        RunRequest(parameters={"seed": 0})
    )
    digest = result.outputs.hash_of("s1")
    assert digest is not None
    await store.scrub(digest)
    assert "s1" in result.outputs
    with pytest.raises(OutputNotRetainedError, match="'s1'") as caught:
        result.outputs.get("s1", "default")
    assert caught.value.content_hash == digest
