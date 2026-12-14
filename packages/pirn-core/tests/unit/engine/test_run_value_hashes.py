"""The engine hashes each value once per run (PIR-886).

A value is needed as its knot's output hash, its ``DataStore`` key, its lineage
row and an input hash of every child — including a ``RECEIVE_ERRORS`` child, which
receives it wrapped in ``Ok``, and a child that is skipped because a sibling
failed.  Since PIR-884 a payload's hash covers its data, so every extra hash was
an extra pass over the data.
"""

from __future__ import annotations

import threading
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from typing import Any, ClassVar

import numpy as np
import pytest

from pirn.core.content_hasher import ContentHasher
from pirn.core.error_policy import ErrorPolicy
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.ok import Ok
from pirn.core.payload import Payload
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_request import RunRequest
from pirn.engine.run_value_hashes import RunValueHashes
from pirn.tapestry import Tapestry


@dataclass(frozen=True)
class _Frame(PirnOpaqueValue):
    source: str

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"source": self.source}


class _Signal(Payload[_Frame, np.ndarray]):
    """A test payload carrying an array."""


class _Produced:
    """Every value the knots below returned, so the test can find them by identity."""

    values: ClassVar[list[object]] = []


@KnotFactory.knot
async def _source() -> _Signal:
    value = _Signal(_Frame("src"), np.arange(1000.0))
    _Produced.values.append(value)
    return value


@KnotFactory.knot
async def _scale(x: _Signal) -> _Signal:
    value = _Signal(_Frame("scaled"), x.data * 2.0)
    _Produced.values.append(value)
    return value


@KnotFactory.knot
async def _total(x: _Signal) -> dict[str, float]:
    value = {"total": float(x.data.sum())}
    _Produced.values.append(value)
    return value


@KnotFactory.knot
async def _combine(x: _Signal, y: _Signal) -> int:
    return int(x.data.size + y.data.size)


@KnotFactory.knot
async def _observe(x: Any) -> str:
    return "ok" if isinstance(x, Ok) else "not ok"


@KnotFactory.knot
async def _boom() -> int:
    raise RuntimeError("boom")


@KnotFactory.knot
async def _needs_both(x: _Signal, y: int) -> int:
    return y


class _HashCounter:
    """Counts ``ContentHasher.hash`` and ``content_digest`` calls per argument identity."""

    def __init__(self) -> None:
        self.hash_calls: Counter[int] = Counter()
        self.digest_calls: Counter[int] = Counter()
        self.held: list[object] = []
        self._real_hash = ContentHasher.hash
        self._real_digest = ContentHasher.content_digest

    def hash(self, value: Any, *, strict: bool = False) -> str:
        self.hash_calls[id(value)] += 1
        self.held.append(value)
        return self._real_hash(value, strict=strict)

    def content_digest(self, value: Any) -> str:
        self.digest_calls[id(value)] += 1
        self.held.append(value)
        return self._real_digest(value)


@pytest.fixture
def counter(monkeypatch: pytest.MonkeyPatch) -> _HashCounter:
    _Produced.values.clear()
    counting = _HashCounter()
    monkeypatch.setattr(ContentHasher, "hash", staticmethod(counting.hash))
    monkeypatch.setattr(ContentHasher, "content_digest", staticmethod(counting.content_digest))
    return counting


async def test_each_value_is_hashed_exactly_once_per_run(counter: _HashCounter) -> None:
    # Arrange — src feeds three children directly, one of them through
    # RECEIVE_ERRORS (it sees ``Ok(src)``), and one child is skipped because a
    # sibling parent failed, so its parent hashes are recomputed by lineage.
    with Tapestry() as tapestry:
        src = _source(_config=KnotConfig(id="src"))
        scaled = _scale(x=src, _config=KnotConfig(id="scaled"))
        _total(x=src, _config=KnotConfig(id="total"))
        _combine(x=src, y=scaled, _config=KnotConfig(id="combine"))
        _observe(x=src, _config=KnotConfig(id="observe", error_policy=ErrorPolicy.RECEIVE_ERRORS))
        boom = _boom(_config=KnotConfig(id="boom"))
        _needs_both(x=src, y=boom, _config=KnotConfig(id="needs_both"))

    # Act
    result = await tapestry.run(RunRequest())

    # Assert
    assert "needs_both" in result.skipped
    assert result.outputs["observe"] == "ok"
    # Every output the run kept, by identity — the objects the engine hashed.
    assert set(result.outputs) == {"src", "scaled", "total", "combine", "observe"}
    for knot_id, value in result.outputs.items():
        assert counter.hash_calls[id(value)] == 1, knot_id
    payload_data = [value.data for value in result.outputs.values() if isinstance(value, _Signal)]
    assert len(payload_data) == 2
    for data in payload_data:
        assert counter.digest_calls[id(data)] == 1


async def test_two_runs_each_hash_their_values_once(counter: _HashCounter) -> None:
    # Arrange — the cache is per run: a second run hashes its own values once.
    with Tapestry() as tapestry:
        src = _source(_config=KnotConfig(id="src"))
        _total(x=src, _config=KnotConfig(id="a"))
        _total(x=src, _config=KnotConfig(id="b"))

    # Act
    await tapestry.run(RunRequest())
    await tapestry.run(RunRequest())

    # Assert
    sources = [value for value in _Produced.values if isinstance(value, _Signal)]
    assert len(sources) == 2
    for value in sources:
        assert counter.hash_calls[id(value)] == 1


class TestRunValueHashes:
    def test_hash_matches_content_hasher(self) -> None:
        cache = RunValueHashes()
        value = {"a": [1, 2, 3]}

        assert cache.hash(value) == ContentHasher.hash(value)

    def test_ok_hash_matches_content_hasher_and_reuses_the_inner_hash(self) -> None:
        # Arrange
        cache = RunValueHashes()
        inner = _Signal(_Frame("s"), np.arange(4.0))
        inner_hash = cache.hash(inner)

        # Act
        wrapped = cache.hash(Ok(value=inner))

        # Assert
        assert wrapped == ContentHasher.hash(Ok(value=inner))
        assert wrapped != inner_hash

    def test_ok_hash_tells_different_payload_data_apart(self) -> None:
        first = Ok(value=_Signal(_Frame("s"), np.zeros(3)))
        second = Ok(value=_Signal(_Frame("s"), np.ones(3)))

        assert ContentHasher.hash(first) != ContentHasher.hash(second)

    def test_equal_but_distinct_values_are_each_hashed(self) -> None:
        # Identity, not equality, is the key: a second list is a second value.
        cache = RunValueHashes()
        first, second = [1, 2], [1, 2]

        assert cache.hash(first) == cache.hash(second)
        assert len(cache._by_identity) == 2

    def test_the_cache_keeps_hashed_values_alive(self) -> None:
        # A held value cannot be freed, so its id cannot be reused in the run.
        cache = RunValueHashes()
        cache.hash([1, 2, 3])

        (held, _digest) = next(iter(cache._by_identity.values()))
        assert held == [1, 2, 3]

    def test_an_output_is_hashed_fresh_even_when_cached(self) -> None:
        # Arrange — the knot mutated an input it had received and returned it.
        cache = RunValueHashes()
        value = {"x": [1]}
        as_input = cache.hash(value)
        value["x"].append(2)

        # Act
        as_output = cache.hash_output(value)

        # Assert
        assert as_output != as_input
        assert as_output == ContentHasher.hash({"x": [1, 2]})
        assert cache.hash(value) == as_output


class TestNeverKeyedBySentinel:
    def test_values_without_a_canonical_form_get_distinct_content_keys(self) -> None:
        # Arrange — ``Decimal`` has no canonical form: ``hash`` returns the
        # shared ``sha256:unhashable:Decimal`` sentinel for both.
        cache = RunValueHashes()
        first, second = Decimal("1.5"), Decimal("2.5")
        assert ContentHasher.hash(first) == ContentHasher.hash(second)

        # Act
        first_key, second_key = cache.hash_output(first), cache.hash_output(second)

        # Assert
        assert "unhashable" not in first_key
        assert first_key != second_key
        assert first_key == RunValueHashes().hash_output(Decimal("1.5"))

    def test_values_that_do_not_pickle_get_a_unique_key(self) -> None:
        cache = RunValueHashes()

        first_key = cache.hash_output(threading.Lock())
        second_key = cache.hash_output(threading.Lock())

        assert first_key.startswith("sha256:identity:")
        assert first_key != second_key


@KnotFactory.knot
async def _price(amount: str) -> Any:
    return Decimal(amount)


async def test_two_unhashable_outputs_do_not_share_a_data_store_entry() -> None:
    # Arrange
    with Tapestry() as tapestry:
        _price(amount="1.5", _config=KnotConfig(id="low"))
        _price(amount="2.5", _config=KnotConfig(id="high"))

    # Act
    result = await tapestry.run(RunRequest())

    # Assert
    rows = {row.knot_id: row for row in result.lineage}
    low, high = rows["low"].output_hash, rows["high"].output_hash
    assert low is not None and high is not None
    assert low != high
    assert await tapestry.data_store.get(low) == Decimal("1.5")
    assert await tapestry.data_store.get(high) == Decimal("2.5")
