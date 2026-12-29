"""InMemoryHistory eviction and latest-row lookup do not scan buckets (PIR-904)."""

from __future__ import annotations

from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.run_outputs import RunOutputs
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.exceptions.output_not_retained_error import OutputNotRetainedError
from pirn.tapestry import Tapestry

_epoch = datetime(2026, 1, 1, tzinfo=UTC)


class _NoScanDeque(deque[Any]):
    """A bucket that fails the test if anything iterates it."""

    def __iter__(self) -> Any:
        raise AssertionError("bucket was scanned")


def _row(run_id: str, knot_id: str, finished: int) -> KnotLineage:
    return KnotLineage(
        run_id=run_id,
        knot_id=knot_id,
        knot_class="K",
        knot_config_hash="cfg",
        output_hash=f"sha256:{run_id}",
        parent_input_hashes={"x": "sha256:in"},
        outcome="ok",
        dispatcher="LocalDispatcher",
        started_at=_epoch,
        finished_at=_epoch + timedelta(seconds=finished),
    )


def _run(run_id: str, finished: int) -> RunResult:
    return RunResult(
        run_id=run_id,
        terminals_requested=[],
        outputs={},
        lineage=[_row(run_id, "k", finished)],
        started_at=_epoch,
        finished_at=_epoch,
        dispatcher="LocalDispatcher",
    )


async def test_evicting_the_oldest_run_pops_buckets_without_scanning_them() -> None:
    history = InMemoryHistory(max_runs=3, round_trip=False)
    for i in range(3):
        await history.record_run(_run(f"r{i}", i))
    for index in (history._lineage_by_knot, history._lineage_by_input):  # pyright: ignore[reportPrivateUsage]  # the bucket type is what is pinned
        for key, bucket in list(index.items()):
            index[key] = _NoScanDeque(bucket)
    await history.record_run(_run("r3", 3))
    assert await history.get_run("r0") is None
    latest = await history.query_latest_lineage_by_knot_id("k")
    assert latest is not None and latest.run_id == "r3"


async def test_latest_row_is_by_finished_at_not_recording_order() -> None:
    history = InMemoryHistory(max_runs=10, round_trip=False)
    await history.record_run(_run("late", 50))
    await history.record_run(_run("early", 10))
    await history.record_run(_run("tie", 50))
    latest = await history.query_latest_lineage_by_knot_id("k")
    assert latest is not None and latest.run_id == "late"


async def test_evicting_the_latest_row_falls_back_to_the_newest_remaining() -> None:
    history = InMemoryHistory(max_runs=2, round_trip=False)
    await history.record_run(_run("newest", 99))
    await history.record_run(_run("a", 1))
    await history.record_run(_run("b", 2))
    latest = await history.query_latest_lineage_by_knot_id("k")
    assert latest is not None and latest.run_id == "b"
    assert await history.query_latest_lineage_by_knot_id("unknown") is None


@KnotFactory.knot
async def _double(x: int) -> int:
    return x * 2


async def test_a_recorded_run_keeps_hashes_and_reads_values_through_the_store() -> None:
    store = InMemoryDataStore(max_values=2)
    history = InMemoryHistory(round_trip=False)
    with Tapestry(history=history, data_store=store) as tapestry:
        _double(x=Parameter("x", int, _config=KnotConfig(id="x")), _config=KnotConfig(id="d"))
    first = await tapestry.run(RunRequest(parameters={"x": 21}))
    stored = await history.get_run(first.run_id)
    assert stored is not None
    assert isinstance(stored.outputs, RunOutputs)
    assert not stored.outputs.is_held("d")
    assert stored.outputs["d"] == 42
    # Two more runs push the first run's values out of the bounded store.
    await tapestry.run(RunRequest(parameters={"x": 1}))
    await tapestry.run(RunRequest(parameters={"x": 2}))
    with pytest.raises(OutputNotRetainedError, match="'d'"):
        stored.outputs["d"]


async def test_a_round_tripped_run_has_hashes_and_no_store() -> None:
    store = InMemoryDataStore()
    history = InMemoryHistory(round_trip=True)
    with Tapestry(history=history, data_store=store) as tapestry:
        _double(x=Parameter("x", int, _config=KnotConfig(id="x")), _config=KnotConfig(id="d"))
    result = await tapestry.run(RunRequest(parameters={"x": 4}))
    stored = await history.get_run(result.run_id)
    assert stored is not None
    assert stored.outputs.hash_of("d") == result.outputs.hash_of("d")
    with pytest.raises(OutputNotRetainedError, match="no data store attached"):
        stored.outputs["d"]
    assert stored.reading_values_from(store).outputs["d"] == 8
