"""Tests for InMemoryHistory."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.core.knot_lineage import KnotLineage
from pirn.core.run_result import RunResult


def _make_lineage(
    *,
    run_id: str = "run-1",
    knot_id: str = "knot-a",
    knot_class: str = "MyKnot",
    knot_config_hash: str = "cfg-hash",
    output_hash: str | None = "sha256:out",
    parent_input_hashes: dict[str, str] | None = None,
    outcome: str = "ok",
    finished_at: datetime | None = None,
) -> KnotLineage:
    now = datetime.now(UTC)
    return KnotLineage(
        run_id=run_id,
        knot_id=knot_id,
        knot_class=knot_class,
        knot_config_hash=knot_config_hash,
        output_hash=output_hash,
        parent_input_hashes=parent_input_hashes or {},
        outcome=outcome,
        dispatcher="LocalDispatcher",
        started_at=now,
        finished_at=finished_at if finished_at is not None else now,
    )


def _make_result(
    *,
    run_id: str = "run-1",
    actor: str | None = None,
    parent_run_id: str | None = None,
    lineage: list[KnotLineage] | None = None,
    outputs: dict[str, object] | None = None,
) -> RunResult:
    # A real RunResult, not a mock: the suite conftest round-trips every
    # InMemoryHistory through RunRecordJson, as a persistent backend would.
    now = datetime.now(UTC)
    return RunResult(
        run_id=run_id,
        terminals_requested=[],
        outputs=outputs or {},
        lineage=lineage or [],
        started_at=now,
        finished_at=now,
        dispatcher="LocalDispatcher",
        actor=actor,
        parent_run_id=parent_run_id,
    )


class TestInMemoryHistory(unittest.IsolatedAsyncioTestCase):
    """InMemoryHistory: record/query semantics for runs and lineage."""

    def setUp(self) -> None:
        self.history = InMemoryHistory()

    async def test_get_run_returns_none_for_missing(self) -> None:
        result = await self.history.get_run("nonexistent")
        self.assertIsNone(result)

    async def test_record_and_get_run(self) -> None:
        result = _make_result(run_id="run-1")
        await self.history.record_run(result)
        retrieved = await self.history.get_run("run-1")
        self.assertEqual(retrieved, result)

    async def test_record_run_indexes_by_actor(self) -> None:
        result = _make_result(run_id="run-1", actor="user-a")
        await self.history.record_run(result)
        runs = await self.history.query_runs_by_actor("user-a")
        self.assertEqual(len(runs), 1)
        self.assertEqual(runs[0], result)

    async def test_query_runs_by_actor_empty_for_unknown(self) -> None:
        runs = await self.history.query_runs_by_actor("nobody")
        self.assertEqual(runs, [])

    async def test_record_run_without_actor_not_indexed_by_actor(self) -> None:
        result = _make_result(run_id="run-1", actor=None)
        await self.history.record_run(result)
        self.assertEqual(await self.history.query_runs_by_actor("nobody"), [])

    async def test_children_of_returns_empty_for_no_children(self) -> None:
        children = await self.history.children_of("run-1")
        self.assertEqual(children, [])

    async def test_children_of_returns_child_runs(self) -> None:
        parent = _make_result(run_id="parent-1")
        child = _make_result(run_id="child-1", parent_run_id="parent-1")
        await self.history.record_run(parent)
        await self.history.record_run(child)
        children = await self.history.children_of("parent-1")
        self.assertIn(child, children)

    async def test_lineage_indexed_by_output_hash(self) -> None:
        lin = _make_lineage(run_id="run-1", knot_id="k1", output_hash="sha256:out1")
        result = _make_result(run_id="run-1", lineage=[lin])
        await self.history.record_run(result)
        records = await self.history.query_lineage_by_output_hash("sha256:out1")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].knot_id, "k1")

    async def test_lineage_indexed_by_input_hash(self) -> None:
        lin = _make_lineage(
            run_id="run-1",
            knot_id="k2",
            parent_input_hashes={"x": "sha256:inp"},
        )
        result = _make_result(run_id="run-1", lineage=[lin])
        await self.history.record_run(result)
        records = await self.history.query_lineage_by_input_hash("sha256:inp")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].knot_id, "k2")

    async def test_lineage_indexed_by_knot_id(self) -> None:
        lin = _make_lineage(run_id="run-1", knot_id="knot-xyz")
        result = _make_result(run_id="run-1", lineage=[lin])
        await self.history.record_run(result)
        records = await self.history.query_lineage_by_knot_id("knot-xyz")
        self.assertEqual(len(records), 1)

    async def test_query_latest_lineage_by_knot_id_returns_the_newest(self) -> None:
        older = _make_lineage(
            run_id="run-1",
            knot_id="k-keyed",
            output_hash="sha256:v1",
            finished_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        newer = _make_lineage(
            run_id="run-2",
            knot_id="k-keyed",
            output_hash="sha256:v2",
            finished_at=datetime(2026, 6, 1, tzinfo=UTC),
        )
        # Recorded out of chronological order, so a naive "last inserted"
        # read would get this wrong.
        await self.history.record_run(_make_result(run_id="run-1", lineage=[older]))
        await self.history.record_run(_make_result(run_id="run-2", lineage=[newer]))

        latest = await self.history.query_latest_lineage_by_knot_id("k-keyed")

        assert latest is not None
        self.assertEqual(latest.output_hash, "sha256:v2")

    async def test_query_latest_lineage_by_knot_id_returns_none_when_absent(self) -> None:
        latest = await self.history.query_latest_lineage_by_knot_id("no-such-knot")
        self.assertIsNone(latest)

    async def test_lineage_without_output_hash_not_indexed_by_output(self) -> None:
        lin = _make_lineage(run_id="run-1", knot_id="k3", output_hash=None, outcome="err")
        result = _make_result(run_id="run-1", lineage=[lin])
        await self.history.record_run(result)
        records = await self.history.query_lineage_by_output_hash("sha256:none")
        self.assertEqual(records, [])

    async def test_query_returns_copy_not_internal_list(self) -> None:
        lin = _make_lineage(run_id="run-1", knot_id="k1")
        result = _make_result(run_id="run-1", lineage=[lin])
        await self.history.record_run(result)
        records = await self.history.query_lineage_by_knot_id("k1")
        records.clear()
        # Subsequent query still returns data
        records2 = await self.history.query_lineage_by_knot_id("k1")
        self.assertEqual(len(records2), 1)

    async def test_multiple_runs_same_actor(self) -> None:
        r1 = _make_result(run_id="run-1", actor="alice")
        r2 = _make_result(run_id="run-2", actor="alice")
        await self.history.record_run(r1)
        await self.history.record_run(r2)
        runs = await self.history.query_runs_by_actor("alice")
        self.assertEqual(len(runs), 2)


class TestInMemoryHistoryEviction(unittest.IsolatedAsyncioTestCase):
    """Being ephemeral, the store keeps a bounded window rather than everything.

    This is the growth guard that used to live in ``LoopSubTapestry`` as an
    ``isinstance(outer_history, InMemoryHistory)`` check that skipped recording
    altogether. Moving it here makes loop history *bounded* instead of *absent*,
    and means the engine never has to ask what class a store is. See PIR-765.
    """

    async def test_keeps_the_most_recent_runs_within_the_bound(self) -> None:
        history = InMemoryHistory(max_runs=3)
        for index in range(5):
            await history.record_run(_make_result(run_id=f"run-{index}"))
        self.assertIsNone(await history.get_run("run-0"))
        self.assertIsNone(await history.get_run("run-1"))
        for index in (2, 3, 4):
            self.assertIsNotNone(await history.get_run(f"run-{index}"))

    async def test_eviction_purges_the_lineage_indexes(self) -> None:
        """Bounding `_runs` alone would leave lineage growing without limit."""
        history = InMemoryHistory(max_runs=1)
        await history.record_run(
            _make_result(
                run_id="old",
                lineage=[
                    _make_lineage(
                        run_id="old",
                        knot_id="k",
                        output_hash="sha256:old",
                        parent_input_hashes={"p": "sha256:in-old"},
                    )
                ],
            )
        )
        await history.record_run(
            _make_result(
                run_id="new",
                lineage=[
                    _make_lineage(
                        run_id="new",
                        knot_id="k",
                        output_hash="sha256:new",
                        parent_input_hashes={"p": "sha256:in-new"},
                    )
                ],
            )
        )
        self.assertEqual(await history.query_lineage_by_output_hash("sha256:old"), [])
        self.assertEqual(await history.query_lineage_by_input_hash("sha256:in-old"), [])
        surviving = await history.query_lineage_by_knot_id("k")
        self.assertEqual([rec.run_id for rec in surviving], ["new"])
        self.assertEqual(len(await history.query_lineage_by_output_hash("sha256:new")), 1)

    async def test_eviction_purges_the_actor_and_parent_indexes(self) -> None:
        history = InMemoryHistory(max_runs=1)
        await history.record_run(_make_result(run_id="old", actor="alice", parent_run_id="p"))
        await history.record_run(_make_result(run_id="new", actor="alice", parent_run_id="p"))
        self.assertEqual([r.run_id for r in await history.query_runs_by_actor("alice")], ["new"])
        self.assertEqual([r.run_id for r in await history.children_of("p")], ["new"])

    async def test_default_bound_does_not_evict_in_ordinary_use(self) -> None:
        history = InMemoryHistory()
        for index in range(50):
            await history.record_run(_make_result(run_id=f"run-{index}"))
        self.assertIsNotNone(await history.get_run("run-0"))


class _Opaque:
    """A value with no JSON form."""


class TestInMemoryHistoryRoundTrip(unittest.IsolatedAsyncioTestCase):
    """``round_trip`` makes the store read back what a persistent backend would (PIR-878)."""

    async def test_off_keeps_hashes_and_reads_values_through_the_store(self) -> None:
        from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
        from pirn.core.run_outputs import RunOutputs

        store = InMemoryDataStore()
        value = _Opaque()
        await store.put("sha256:k", value)
        history = InMemoryHistory(round_trip=False)
        result = _make_result().model_copy(
            update={"outputs": RunOutputs(hashes={"k": "sha256:k"}, held={"k": value}, store=store)}
        )
        await history.record_run(result)
        retrieved = await history.get_run("run-1")
        assert retrieved is not None
        self.assertFalse(retrieved.outputs.is_held("k"))
        self.assertIs(retrieved.outputs["k"], value)

    async def test_on_stores_hashes_and_keeps_lineage(self) -> None:
        from pirn.core.run_outputs import RunOutputs

        history = InMemoryHistory(round_trip=True)
        result = _make_result(lineage=[_make_lineage()]).model_copy(
            update={"outputs": RunOutputs(hashes={"k": "sha256:k"}, held={"k": _Opaque()})}
        )
        await history.record_run(result)
        retrieved = await history.get_run("run-1")
        assert retrieved is not None
        self.assertIsNot(retrieved, result)
        self.assertEqual(retrieved.outputs.output_hashes, {"k": "sha256:k"})
        self.assertIsNone(retrieved.outputs.store)
        self.assertEqual(retrieved.lineage, result.lineage)
        indexed = await history.query_lineage_by_output_hash("sha256:out")
        self.assertEqual([rec.knot_id for rec in indexed], ["knot-a"])

    async def test_unset_follows_the_class_default(self) -> None:
        original = InMemoryHistory.default_round_trip
        try:
            InMemoryHistory.default_round_trip = False
            off = InMemoryHistory()
            InMemoryHistory.default_round_trip = True
            on = InMemoryHistory()
        finally:
            InMemoryHistory.default_round_trip = original
        live = _make_result(lineage=[_make_lineage()])
        await off.record_run(live)
        await on.record_run(live)
        from_off = await off.get_run("run-1")
        from_on = await on.get_run("run-1")
        assert from_off is not None and from_on is not None
        # Off keeps the very lineage rows; on parses them back from JSON.
        self.assertIs(from_off.lineage[0], live.lineage[0])
        self.assertIsNot(from_on.lineage[0], live.lineage[0])
