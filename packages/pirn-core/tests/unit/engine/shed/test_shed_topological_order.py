"""``Shed.topological_order`` keeps its exact order after PIR-854.

PIR-854 replaced the ready list that was re-sorted after every pop with a heap.
The engine reports lineage, exceptions, skips and outputs in an order derived
from this one (``DependencyTracker.topo_index``), so the new order has to match
the old one knot for knot.  ``ReferenceTopologicalOrder`` keeps the old
algorithm as an oracle; these tests compare the two over hand-built shapes and
over seeded random DAGs.
"""

from __future__ import annotations

import random

import pytest

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.engine.shed.edge import Edge
from pirn.engine.shed.shed import Shed
from pirn.engine.shed.shed_error import ShedError
from tests.unit.engine.shed.reference_topological_order import ReferenceTopologicalOrder


class _ShedBuilder:
    """Builds a shed straight from ids and edges, as the engine's merge does.

    ``topological_order`` reads only the ids and edges, so every entry shares
    one placeholder knot.  An edge listed twice is two inputs fed by the same
    parent, which the shed records as two edges.
    """

    def __init__(self) -> None:
        self._placeholder: Knot = Parameter("p", int, _config=KnotConfig(id="placeholder"))
        self.shed = Shed()

    def knot(self, knot_id: str) -> _ShedBuilder:
        self.shed.knots[knot_id] = self._placeholder
        self.shed.children_by_parent.setdefault(knot_id, [])
        self.shed.edges_by_child.setdefault(knot_id, [])
        return self

    def edge(self, parent_id: str, child_id: str) -> _ShedBuilder:
        edges = self.shed.edges_by_child.setdefault(child_id, [])
        edges.append(Edge(child_id=child_id, parent_id=parent_id, name=f"in{len(edges)}"))
        self.shed.children_by_parent.setdefault(parent_id, []).append(child_id)
        return self

    @classmethod
    def of(cls, ids: list[str], edges: list[tuple[str, str]]) -> Shed:
        builder = cls()
        for knot_id in ids:
            builder.knot(knot_id)
        for parent_id, child_id in edges:
            builder.edge(parent_id, child_id)
        return builder.shed


class _RandomDag:
    """A seeded random DAG whose ids are chosen to tie and mis-sort.

    Ids mix ``k2``/``k10`` (lexicographic is not numeric), upper and lower case,
    zero padding, prefixes of one another and a non-ASCII id, so ties in the
    ready set are broken by every kind of string comparison.  Knots are
    inserted, and their edges listed, in shuffled orders, because neither may
    affect the result.
    """

    _STYLES = ("k{}", "K{}", "k{:03d}", "a{}", "a{}_", "é{}", "{}")

    @classmethod
    def build(cls, seed: int) -> Shed:
        rng = random.Random(seed)
        size = rng.randint(1, 120)
        style = rng.choice(cls._STYLES)
        ids = [style.format(i) for i in range(size)]
        # Edges only run forward in ``rank``, which keeps the graph acyclic.
        rank = ids[:]
        rng.shuffle(rank)
        density = rng.choice((0.0, 0.01, 0.05, 0.2, 0.6))
        edges: list[tuple[str, str]] = []
        for child_index, child_id in enumerate(rank):
            for parent_id in rank[:child_index]:
                if rng.random() < density:
                    edges.append((parent_id, child_id))
                    if rng.random() < 0.1:
                        edges.append((parent_id, child_id))
        rng.shuffle(edges)
        insertion = ids[:]
        rng.shuffle(insertion)
        return _ShedBuilder.of(insertion, edges)


def _wide_fan_out_fan_in(width: int) -> Shed:
    # p feeds width knots; pairs of them feed a reducer; every reducer feeds one sink.
    ids = ["p", "sink"] + [f"w{i}" for i in range(width)] + [f"r{i}" for i in range(width // 2)]
    edges = [("p", f"w{i}") for i in range(width)]
    for i in range(width // 2):
        edges += [(f"w{2 * i}", f"r{i}"), (f"w{2 * i + 1}", f"r{i}"), (f"r{i}", "sink")]
    return _ShedBuilder.of(ids, edges)


_SHAPES: dict[str, Shed] = {
    "empty": _ShedBuilder.of([], []),
    "single": _ShedBuilder.of(["only"], []),
    "flat": _ShedBuilder.of([f"k{i}" for i in range(500)], []),
    "flat_reverse_insertion": _ShedBuilder.of([f"k{i}" for i in reversed(range(500))], []),
    "deep_chain": _ShedBuilder.of(
        [f"k{i}" for i in range(400)], [(f"k{i}", f"k{i + 1}") for i in range(399)]
    ),
    "chain_named_against_its_order": _ShedBuilder.of(
        ["z", "y", "x", "w"], [("z", "y"), ("y", "x"), ("x", "w")]
    ),
    "diamond": _ShedBuilder.of(
        ["a", "b", "c", "d"], [("a", "b"), ("a", "c"), ("b", "d"), ("c", "d")]
    ),
    "diamond_with_a_doubled_edge": _ShedBuilder.of(
        ["a", "b", "c", "d"], [("a", "b"), ("a", "c"), ("b", "d"), ("b", "d"), ("c", "d")]
    ),
    "wide_fan_out_fan_in": _wide_fan_out_fan_in(300),
    "ties_across_levels": _ShedBuilder.of(
        # ``b`` is ready only after ``A`` resolves, yet still pops before the
        # ``c`` and ``z`` that were ready from the start: the ready set is
        # ordered by id, and ``a10`` sorts before ``a2``.
        ["z", "c", "b", "a10", "a2", "A"],
        [("A", "b"), ("A", "a2"), ("A", "a10")],
    ),
}


@pytest.mark.parametrize("shape", sorted(_SHAPES))
def test_order_matches_the_pre_pir_854_order_for_each_shape(shape: str) -> None:
    # Arrange
    shed = _SHAPES[shape]

    # Act
    order = shed.topological_order()

    # Assert
    assert order == ReferenceTopologicalOrder.order(shed)


@pytest.mark.parametrize("seed", range(300))
def test_order_matches_the_pre_pir_854_order_over_random_dags(seed: int) -> None:
    # Arrange
    shed = _RandomDag.build(seed)

    # Act
    order = shed.topological_order()

    # Assert
    assert order == ReferenceTopologicalOrder.order(shed)


def test_ties_are_broken_by_id_not_by_insertion_or_readiness() -> None:
    # Arrange: the expectation is written out, so the oracle is checked too.
    shed = _SHAPES["ties_across_levels"]

    # Act
    order = shed.topological_order()

    # Assert
    assert order == ["A", "a10", "a2", "b", "c", "z"]


def test_a_flat_graph_is_its_ids_sorted() -> None:
    # Arrange
    shed = _SHAPES["flat_reverse_insertion"]

    # Act
    order = shed.topological_order()

    # Assert
    assert order == sorted(f"k{i}" for i in range(500))


def test_a_cycle_still_raises() -> None:
    # Arrange
    shed = _ShedBuilder.of(["a", "b", "c"], [("a", "b"), ("b", "c"), ("c", "b")])

    # Act / Assert
    with pytest.raises(ShedError, match="cycle detected during topological sort"):
        shed.topological_order()
    with pytest.raises(ShedError):
        ReferenceTopologicalOrder.order(shed)


def test_a_parent_missing_from_the_shed_still_raises() -> None:
    # Arrange: an edge from an id the shed does not hold never releases its
    # child, which both algorithms report as a cycle.
    shed = _ShedBuilder.of(["a", "b"], [("ghost", "b")])

    # Act / Assert
    with pytest.raises(ShedError, match="cycle detected during topological sort"):
        shed.topological_order()
