"""A run's lineage is recorded in the same order as before PIR-854.

PIR-854 changed how ``Shed.topological_order`` finds its order, not the order
itself.  Lineage order is derived from it, so each graph below is run twice:
once with ``Shed.topological_order`` swapped for the pre-PIR-854 algorithm
(``ReferenceTopologicalOrder``), once as shipped.  Every lineage record --
including the inner run of a sub-tapestry -- must serialise to the same bytes in
the same position, once the fields that differ between any two runs (run ids
and timestamps) are set aside.
"""

from __future__ import annotations

import json
import random
from collections.abc import Callable
from typing import Any

import pytest

from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.engine.shed.shed import Shed
from pirn.nodes.sub_tapestry import SubTapestry
from pirn.tapestry import Tapestry
from tests.unit.engine.shed.reference_topological_order import ReferenceTopologicalOrder

pytestmark = pytest.mark.timeout(60)


@KnotFactory.knot
async def _src() -> int:
    return 1


@KnotFactory.knot
async def _one(a: int) -> int:
    return a + 1


@KnotFactory.knot
async def _two(a: int, b: int) -> int:
    return a + b


@KnotFactory.knot
async def _boom(a: int) -> int:
    raise ValueError(f"boom on {a}")


class _InnerDiamond(SubTapestry):
    """A sub-tapestry whose inner run is a diamond plus a flat row of sources."""

    async def process(self, a: int, **_: Any) -> Knot:
        top = Parameter("a", int, default=a, _config=KnotConfig(id="in_top"))
        left = _one(a=top, _config=KnotConfig(id="in_b10"))
        right = _one(a=top, _config=KnotConfig(id="in_b2"))
        for i in (3, 1, 20, 2):
            _src(_config=KnotConfig(id=f"in_s{i}"))
        return _two(a=left, b=right, _config=KnotConfig(id="in_join"))


class _Graphs:
    """The tapestries compared, each built fresh for every run."""

    @staticmethod
    def flat() -> Tapestry:
        with Tapestry() as t:
            for i in reversed(range(60)):
                _src(_config=KnotConfig(id=f"k{i}"))
        return t

    @staticmethod
    def deep_chain() -> Tapestry:
        with Tapestry() as t:
            prev: Knot = _src(_config=KnotConfig(id="c0"))
            for i in range(1, 80):
                prev = _one(a=prev, _config=KnotConfig(id=f"c{i}"))
        return t

    @staticmethod
    def diamond() -> Tapestry:
        with Tapestry() as t:
            top = _src(_config=KnotConfig(id="top"))
            left = _one(a=top, _config=KnotConfig(id="z_left"))
            right = _one(a=top, _config=KnotConfig(id="a_right"))
            _two(a=left, b=right, _config=KnotConfig(id="join"))
        return t

    @staticmethod
    def wide_fan_out_fan_in() -> Tapestry:
        with Tapestry() as t:
            p = Parameter("x", int, default=1, _config=KnotConfig(id="p"))
            row = [_one(a=p, _config=KnotConfig(id=f"w{i}")) for i in range(40)]
            while len(row) > 1:
                row = [
                    _two(a=row[i], b=row[i + 1], _config=KnotConfig(id=f"r{len(row)}_{i}"))
                    for i in range(0, len(row) - 1, 2)
                ] + (row[-1:] if len(row) % 2 else [])
        return t

    @staticmethod
    def ties_with_failures_and_skips() -> Tapestry:
        # Within a level, a knot resolved without running (a child of a failed
        # parent) is recorded before the knots that ran: the sort key's
        # ``dispatched`` field.  Ids are chosen to sort against creation order.
        with Tapestry() as t:
            p = Parameter("x", int, default=1, _config=KnotConfig(id="p"))
            bad = _boom(a=p, _config=KnotConfig(id="b10"))
            good = _one(a=p, _config=KnotConfig(id="b2"))
            _one(a=bad, _config=KnotConfig(id="c1"))
            _one(a=good, _config=KnotConfig(id="c0"))
            _two(a=good, b=good, _config=KnotConfig(id="C"))
            _two(a=bad, b=good, _config=KnotConfig(id="c10"))
        return t

    @staticmethod
    def nested_sub_tapestry() -> Tapestry:
        with Tapestry() as t:
            p = Parameter("x", int, default=1, _config=KnotConfig(id="p"))
            _InnerDiamond(a=p, _config=KnotConfig(id="sub_b"))
            _InnerDiamond(a=p, _config=KnotConfig(id="sub_a"))
            _one(a=p, _config=KnotConfig(id="sibling"))
        return t

    @staticmethod
    def random(seed: int) -> Tapestry:
        rng = random.Random(seed)
        style = rng.choice(("k{}", "K{}", "k{:03d}", "a{}_", "{}"))
        with Tapestry() as t:
            made: list[Knot] = []
            for i in range(rng.randint(1, 60)):
                knot_id = style.format(i)
                arity = 0 if not made else rng.choice((0, 1, 1, 2, 2))
                config = KnotConfig(id=knot_id)
                if arity == 0:
                    made.append(_src(_config=config))
                elif arity == 1 and rng.random() < 0.1:
                    made.append(_boom(a=rng.choice(made), _config=config))
                elif arity == 1:
                    made.append(_one(a=rng.choice(made), _config=config))
                else:
                    # Both inputs may name the same parent: a doubled edge.
                    made.append(_two(a=rng.choice(made), b=rng.choice(made), _config=config))
        return t


class _LineageCapture:
    """Runs a tapestry and serialises every lineage record it produced."""

    # Fields that differ between any two runs of the same graph: run ids and
    # timestamps, and the id a container records for its inner run.
    _VOLATILE = frozenset({"run_id", "started_at", "finished_at", "error_record_id"})
    _VOLATILE_EXTRA = frozenset({"inner_run_id"})

    @classmethod
    async def capture(cls, build: Callable[[], Tapestry]) -> list[str]:
        tapestry = build()
        history = tapestry.history
        assert isinstance(history, InMemoryHistory)
        result = await tapestry.run(RunRequest())
        records = cls._serialise(result)
        for child in sorted(
            await history.children_of(result.run_id), key=lambda r: r.parent_knot_id or ""
        ):
            records.append(f"--- inner run of {child.parent_knot_id}")
            records += cls._serialise(child)
        return records

    @classmethod
    def _serialise(cls, result: RunResult) -> list[str]:
        failed = {record.knot_id for record in result.lineage if record.outcome == "err"}
        serialised: list[str] = []
        for record in result.lineage:
            dumped = record.model_dump(mode="json", exclude=set(cls._VOLATILE))
            dumped["extra"] = {
                key: value
                for key, value in dumped["extra"].items()
                if key not in cls._VOLATILE_EXTRA
            }
            # The hash a child records for a failed parent's ``Err`` differs
            # from run to run; which input it was, and where, does not.
            parents = record.extra.get("parent_knot_ids", {})
            dumped["parent_input_hashes"] = {
                name: "<failed parent>" if parents.get(name) in failed else digest
                for name, digest in record.parent_input_hashes.items()
            }
            serialised.append(json.dumps(dumped, sort_keys=True))
        return serialised


_NAMED: dict[str, Callable[[], Tapestry]] = {
    "flat": _Graphs.flat,
    "deep_chain": _Graphs.deep_chain,
    "diamond": _Graphs.diamond,
    "wide_fan_out_fan_in": _Graphs.wide_fan_out_fan_in,
    "ties_with_failures_and_skips": _Graphs.ties_with_failures_and_skips,
    "nested_sub_tapestry": _Graphs.nested_sub_tapestry,
}


async def _assert_lineage_matches_reference(
    build: Callable[[], Tapestry], monkeypatch: pytest.MonkeyPatch
) -> list[str]:
    with monkeypatch.context() as patched:
        patched.setattr(Shed, "topological_order", ReferenceTopologicalOrder.order)
        before = await _LineageCapture.capture(build)
    after = await _LineageCapture.capture(build)
    assert after == before
    return after


@pytest.mark.parametrize("graph", sorted(_NAMED))
async def test_lineage_is_byte_identical_to_the_pre_pir_854_order(
    graph: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    build = _NAMED[graph]

    # Act / Assert
    records = await _assert_lineage_matches_reference(build, monkeypatch)
    assert records


@pytest.mark.parametrize("seed", range(40))
async def test_lineage_of_a_random_graph_is_byte_identical_to_the_pre_pir_854_order(
    seed: int, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Act / Assert
    await _assert_lineage_matches_reference(lambda: _Graphs.random(seed), monkeypatch)


async def test_the_nested_case_compares_inner_runs_too(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: guard the guard -- the comparison must actually reach the
    # sub-tapestries' inner runs rather than only the outer run.
    build = _Graphs.nested_sub_tapestry

    # Act
    records = await _assert_lineage_matches_reference(build, monkeypatch)

    # Assert
    assert "--- inner run of sub_a" in records
    assert "--- inner run of sub_b" in records
    inner = records[records.index("--- inner run of sub_a") + 1 :]
    assert any('"knot_id": "in_join"' in line for line in inner)
