"""Benchmark: wide, flat graphs -- many knots ready at once (PIR-854).

``Shed.topological_order`` used to re-sort its whole ready list after every
pop, so a graph of *n* knots all ready at once cost O(n^2) before a single knot
ran: about 2.6 s of a 16k-knot run and 99 s of a 64k-knot run.  The ready set
is now a heap.  The ``topological_order`` cases time the sort alone; the run
cases time a whole run of trivial knots, whose per-knot cost should stay flat
as the graph widens.

Run with:
    pytest tests/perf/test_bench_flat_graph.py --benchmark-only
"""

from __future__ import annotations

import asyncio

import pytest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.engine.shed.shed import Shed
from pirn.tapestry import Tapestry


@KnotFactory.knot
async def _const() -> int:
    return 1


def _flat_tapestry(n: int) -> Tapestry:
    """Build *n* independent root knots."""
    with Tapestry() as t:
        for i in range(n):
            _const(_config=KnotConfig(id=f"k{i}"))
    return t


def _flat_shed(n: int) -> Shed:
    """Build a shed of *n* parentless ids, sharing one placeholder knot."""
    placeholder = Parameter("p", int, _config=KnotConfig(id="placeholder"))
    shed = Shed()
    for i in range(n):
        shed.knots[f"k{i}"] = placeholder
        shed.children_by_parent[f"k{i}"] = []
        shed.edges_by_child[f"k{i}"] = []
    return shed


def _run_tapestry(t: Tapestry) -> None:
    asyncio.run(t.run(RunRequest()))


@pytest.mark.benchmark(group="flat-topological-order")
@pytest.mark.parametrize("n", [1_000, 4_000, 16_000, 64_000])
def test_bench_flat_topological_order(benchmark, n: int):
    shed = _flat_shed(n)
    benchmark(shed.topological_order)


@pytest.mark.benchmark(group="flat-run")
@pytest.mark.parametrize("n", [1_000, 4_000, 16_000])
def test_bench_flat_run(benchmark, n: int):
    t = _flat_tapestry(n)
    benchmark.pedantic(_run_tapestry, args=(t,), rounds=3, iterations=1)
