"""Tests for PostgresHistory using a fully-mocked asyncpg pool."""

from __future__ import annotations

import unittest
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.core.knot_lineage import KnotLineage


def _now() -> datetime:
    return datetime.now(UTC)


def _make_lineage(
    *,
    run_id: str = "run-1",
    knot_id: str = "knot-a",
    output_hash: str | None = "sha256:out",
    parent_input_hashes: dict[str, str] | None = None,
    outcome: str = "ok",
    finished_at: datetime | None = None,
) -> KnotLineage:
    now = _now()
    return KnotLineage(
        run_id=run_id,
        knot_id=knot_id,
        knot_class="pkg.MyKnot",
        knot_config_hash="cfg",
        output_hash=output_hash,
        parent_input_hashes=parent_input_hashes or {},
        outcome=outcome,
        dispatcher="LocalDispatcher",
        started_at=now,
        finished_at=finished_at if finished_at is not None else now,
    )


def _make_run_result(
    *,
    run_id: str = "run-1",
    lineage: list[KnotLineage] | None = None,
    parent_run_id: str | None = None,
    parent_knot_id: str | None = None,
) -> Any:
    from pirn.core.run_result import RunResult

    now = _now()
    return RunResult(
        run_id=run_id,
        terminals_requested=[],
        outputs={},
        lineage=lineage or [],
        started_at=now,
        finished_at=now,
        dispatcher="LocalDispatcher",
        actor="tester",
        parent_run_id=parent_run_id,
        parent_knot_id=parent_knot_id,
    )


class _FakePool:
    """Minimal fake asyncpg pool that uses in-memory dicts."""

    def __init__(self) -> None:
        self._runs: dict[str, str] = {}  # run_id -> payload_json
        self._runs_parent: dict[str, str | None] = {}  # run_id -> parent_run_id
        self._lineage: dict[tuple[str, str], str] = {}  # (run_id, knot_id) -> payload_json
        self._lineage_seq: dict[tuple[str, str], int] = {}  # (run_id, knot_id) -> seq
        self._lineage_inputs: list[tuple[str, str, str, str]] = []
        self._schema_version: dict[str, int] = {}

    @asynccontextmanager
    async def acquire(self) -> Any:
        yield _FakeConn(self)


class _FakeConn:
    def __init__(self, pool: _FakePool) -> None:
        self._pool = pool

    async def execute(self, sql: str, *args: Any) -> None:
        if "INSERT INTO pirn_schema_version" in sql or "CREATE TABLE" in sql:
            if "INSERT" in sql:
                component, version = args[0], args[1]
                self._pool._schema_version[component] = version
        elif "INSERT INTO runs" in sql and "ON CONFLICT" in sql:
            run_id = args[0]
            payload_json = args[-1]
            parent_run_id = args[-3]
            # Store payload (last arg) and parent_run_id (third-from-last arg).
            self._pool._runs[run_id] = payload_json
            self._pool._runs_parent[run_id] = parent_run_id
        elif "ALTER TABLE" in sql:
            pass  # schema migration no-op

    async def executemany(self, sql: str, rows: list) -> None:
        if "INSERT INTO lineage" in sql:
            for row in rows:
                run_id, knot_id = row[0], row[1]
                # ... payload_json, seq (PIR-904).
                payload_json, seq = row[-2], row[-1]
                self._pool._lineage[(run_id, knot_id)] = payload_json
                self._pool._lineage_seq[(run_id, knot_id)] = seq
        elif "INSERT INTO lineage_inputs" in sql:
            for row in rows:
                self._pool._lineage_inputs.append(tuple(row))

    async def fetchrow(self, sql: str, *args: Any) -> Any | None:
        if "pirn_schema_version" in sql:
            component = args[0]
            version = self._pool._schema_version.get(component)
            if version is None:
                return None
            return {"version": version}
        if "FROM runs" in sql:
            run_id = args[0]
            payload = self._pool._runs.get(run_id)
            if payload is None:
                return None
            return {"payload_json": payload}
        if "FROM lineage WHERE knot_id" in sql and "ORDER BY finished_at" in sql:
            from pirn.core.knot_lineage import KnotLineage as _KnotLineage

            knot_id = args[0]
            matches = [v for (_, k), v in self._pool._lineage.items() if k == knot_id]
            if not matches:
                return None
            latest = max(
                matches, key=lambda payload: _KnotLineage.model_validate_json(payload).finished_at
            )
            return {"payload_json": latest}
        return None

    async def fetch(self, sql: str, *args: Any) -> list:
        if "FROM lineage WHERE run_id = ANY" in sql:
            wanted = set(args[0])
            keys = sorted(
                (key for key in self._pool._lineage if key[0] in wanted),
                key=lambda key: (key[0], self._pool._lineage_seq[key]),
            )
            return [{"run_id": key[0], "payload_json": self._pool._lineage[key]} for key in keys]
        if "FROM lineage WHERE output_hash" in sql:
            output_hash = args[0]
            return [
                {"payload_json": v}
                for (_, _), v in self._pool._lineage.items()
                if True  # simplistic: return any lineage for testing
            ]
        if "FROM lineage WHERE knot_id" in sql:
            knot_id = args[0]
            return [
                {"payload_json": v} for (_, k), v in self._pool._lineage.items() if k == knot_id
            ]
        if "FROM runs WHERE actor" in sql:
            actor = args[0]
            # We don't track actor separately in fake — return all
            return [{"run_id": k, "payload_json": v} for k, v in self._pool._runs.items()]
        if "FROM runs WHERE parent_run_id" in sql:
            parent_run_id = args[0]
            return [
                {"run_id": run_id, "payload_json": self._pool._runs[run_id]}
                for run_id, p in self._pool._runs_parent.items()
                if p == parent_run_id
            ]
        if "JOIN lineage_inputs" in sql:
            input_hash = args[0]
            matching_keys = {
                (ri, ki) for (ri, ki, _, ih) in self._pool._lineage_inputs if ih == input_hash
            }
            return [
                {"payload_json": self._pool._lineage[(ri, ki)]}
                for (ri, ki) in matching_keys
                if (ri, ki) in self._pool._lineage
            ]
        return []

    async def add_listener(self, channel: str, cb: Any) -> None:
        pass

    async def remove_listener(self, channel: str, cb: Any) -> None:
        pass

    def transaction(self) -> _FakeTx:
        return _FakeTx()


class _FakeTx:
    async def __aenter__(self) -> _FakeTx:
        return self

    async def __aexit__(self, *args: Any) -> None:
        pass


def _make_history() -> PostgresHistory:
    fake_pool = _FakePool()
    return PostgresHistory(pool=fake_pool)


class TestPostgresHistoryInit(unittest.IsolatedAsyncioTestCase):
    async def test_initialized_flag_set_after_first_use(self) -> None:
        history = _make_history()
        await history._ensure_init()
        self.assertTrue(history._initialized)

    async def test_double_init_is_idempotent(self) -> None:
        history = _make_history()
        await history._ensure_init()
        await history._ensure_init()  # must not raise


class TestPostgresHistoryRecordAndQuery(unittest.IsolatedAsyncioTestCase):
    async def test_record_and_get_run(self) -> None:
        history = _make_history()
        result = _make_run_result(run_id="run-001")
        await history.record_run(result)
        retrieved = await history.get_run("run-001")
        self.assertIsNotNone(retrieved)
        self.assertEqual(retrieved.run_id, "run-001")

    async def test_get_run_returns_none_for_missing(self) -> None:
        history = _make_history()
        result = await history.get_run("nonexistent")
        self.assertIsNone(result)

    async def test_lineage_stored_on_record_run(self) -> None:
        history = _make_history()
        lin = _make_lineage(run_id="run-1", knot_id="k1")
        result = _make_run_result(run_id="run-1", lineage=[lin])
        await history.record_run(result)
        # Verify lineage was stored in pool
        self.assertIn(("run-1", "k1"), history._pool._pool._lineage)

    async def test_query_lineage_by_knot_id(self) -> None:
        history = _make_history()
        lin = _make_lineage(run_id="run-1", knot_id="k-xyz")
        result = _make_run_result(run_id="run-1", lineage=[lin])
        await history.record_run(result)
        records = await history.query_lineage_by_knot_id("k-xyz")
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].knot_id, "k-xyz")

    async def test_query_latest_lineage_by_knot_id_returns_the_newest(self) -> None:
        history = _make_history()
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
        await history.record_run(_make_run_result(run_id="run-1", lineage=[older]))
        await history.record_run(_make_run_result(run_id="run-2", lineage=[newer]))

        latest = await history.query_latest_lineage_by_knot_id("k-keyed")

        assert latest is not None
        self.assertEqual(latest.output_hash, "sha256:v2")

    async def test_query_latest_lineage_by_knot_id_returns_none_when_absent(self) -> None:
        history = _make_history()
        latest = await history.query_latest_lineage_by_knot_id("no-such-knot")
        self.assertIsNone(latest)

    async def test_children_of_returns_runs_with_matching_parent(self) -> None:
        history = _make_history()
        await history.record_run(_make_run_result(run_id="parent-1"))
        await history.record_run(
            _make_run_result(run_id="child-1", parent_run_id="parent-1", parent_knot_id="sub")
        )
        await history.record_run(
            _make_run_result(run_id="child-2", parent_run_id="parent-1", parent_knot_id="sub")
        )
        await history.record_run(_make_run_result(run_id="unrelated"))

        children = await history.children_of("parent-1")

        self.assertEqual({c.run_id for c in children}, {"child-1", "child-2"})

    async def test_children_of_returns_empty_for_run_with_no_children(self) -> None:
        history = _make_history()
        await history.record_run(_make_run_result(run_id="lonely"))

        children = await history.children_of("lonely")

        self.assertEqual(children, [])


class TestPostgresHistoryInheritance(unittest.TestCase):
    def test_is_run_history(self) -> None:
        from pirn.backends.base.run_history import RunHistory

        self.assertIsInstance(_make_history(), RunHistory)
