from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING, Any

from pirn.backends.base.run_history import RunHistory
from pirn.backends.base.run_record_json import RunRecordJson
from pirn.backends.postgres.lazy_pool import LazyPool
from pirn.core.knot_lineage import KnotLineage
from pirn.core.knot_source_record import KnotSourceRecord

if TYPE_CHECKING:
    from pirn.core.run_result import RunResult


class PostgresHistory(RunHistory):
    """RunHistory backed by PostgreSQL via asyncpg."""

    _schema_version_ddl = """
        CREATE TABLE IF NOT EXISTS pirn_schema_version (
            component TEXT PRIMARY KEY,
            version INTEGER NOT NULL
        );
    """
    _history_ddl = """
        CREATE TABLE IF NOT EXISTS runs (
            run_id TEXT PRIMARY KEY,
            succeeded BOOLEAN NOT NULL,
            started_at TIMESTAMPTZ NOT NULL,
            finished_at TIMESTAMPTZ NOT NULL,
            dispatcher TEXT NOT NULL,
            actor TEXT,
            trigger TEXT,
            environment_json TEXT,
            runtime_info_json TEXT,
            payload_json JSONB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS lineage (
            run_id TEXT NOT NULL,
            knot_id TEXT NOT NULL,
            knot_class TEXT NOT NULL,
            knot_config_hash TEXT NOT NULL,
            output_hash TEXT,
            outcome TEXT NOT NULL,
            error_record_id TEXT,
            skip_reason TEXT,
            dispatcher TEXT NOT NULL,
            started_at TIMESTAMPTZ NOT NULL,
            finished_at TIMESTAMPTZ NOT NULL,
            payload_json JSONB NOT NULL,
            value_stored BOOLEAN NOT NULL DEFAULT TRUE,
            PRIMARY KEY (run_id, knot_id)
        );
        CREATE INDEX IF NOT EXISTS idx_lineage_output_hash ON lineage(output_hash);
        CREATE INDEX IF NOT EXISTS idx_lineage_knot_id ON lineage(knot_id);
        CREATE INDEX IF NOT EXISTS idx_lineage_class ON lineage(knot_class);
        CREATE TABLE IF NOT EXISTS lineage_inputs (
            run_id TEXT NOT NULL,
            knot_id TEXT NOT NULL,
            input_name TEXT NOT NULL,
            input_hash TEXT NOT NULL,
            PRIMARY KEY (run_id, knot_id, input_name)
        );
        CREATE INDEX IF NOT EXISTS idx_lineage_inputs_hash ON lineage_inputs(input_hash);
        CREATE TABLE IF NOT EXISTS knot_sources (
            source_hash TEXT PRIMARY KEY,
            source_text TEXT NOT NULL,
            knot_class TEXT NOT NULL,
            pirn_version TEXT NOT NULL
        );
    """
    _schema_version = 6

    def __init__(self, *, pool: Any = None, dsn: str | None = None) -> None:
        """Initialise the history store.

        Args:
            pool: An existing ``asyncpg`` connection pool to reuse.
            dsn: PostgreSQL connection string used to create a pool lazily on
                first use.  Mutually exclusive with ``pool``.

        Raises:
            TypeError: If neither ``pool`` nor ``dsn`` is provided.
        """
        self._pool = LazyPool(pool=pool, dsn=dsn)
        self._initialized = False
        self._init_lock: asyncio.Lock = asyncio.Lock()

    async def _ensure_init(self) -> None:
        """Create history tables and apply pending migrations on first call.

        Uses a double-checked lock so concurrent callers don't race to
        create the tables.
        """
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(self._schema_version_ddl)
                await conn.execute(self._history_ddl)
                await self._apply_migrations(conn)
            self._initialized = True

    async def _apply_migrations(self, conn: Any) -> None:
        """Apply any pending schema migrations within an open connection.

        Args:
            conn: An open ``asyncpg`` connection.
        """
        row = await conn.fetchrow(
            "SELECT version FROM pirn_schema_version WHERE component = $1", "history"
        )
        current = row["version"] if row else 0
        for v in range(current, self._schema_version):
            if v + 1 == 2:
                await self.__migrate_v2(conn)
            elif v + 1 == 3:
                await self.__migrate_v3(conn)
            elif v + 1 == 4:
                await self.__migrate_v4(conn)
            elif v + 1 == 5:
                await self.__migrate_v5(conn)
            elif v + 1 == 6:
                await self.__migrate_v6(conn)
        await conn.execute(
            """INSERT INTO pirn_schema_version (component, version)
               VALUES ($1, $2)
               ON CONFLICT (component) DO UPDATE SET version = EXCLUDED.version""",
            "history",
            self._schema_version,
        )

    @staticmethod
    async def __migrate_v2(conn: Any) -> None:
        """Add 7-W provenance columns to the runs table."""
        cols = ("actor TEXT", "trigger TEXT", "environment_json TEXT", "runtime_info_json TEXT")
        for col in cols:
            await conn.execute(f"ALTER TABLE runs ADD COLUMN IF NOT EXISTS {col}")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_actor ON runs(actor)")

    @staticmethod
    async def __migrate_v3(conn: Any) -> None:
        """Add knot_sources table for content-addressed source snapshots."""
        await conn.execute(
            """CREATE TABLE IF NOT EXISTS knot_sources (
                   source_hash TEXT PRIMARY KEY,
                   source_text TEXT NOT NULL,
                   knot_class TEXT NOT NULL,
                   pirn_version TEXT NOT NULL
               )"""
        )

    @staticmethod
    async def __migrate_v4(conn: Any) -> None:
        """Add nesting columns for SubTapestry parent linking."""
        await conn.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_run_id TEXT")
        await conn.execute("ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_knot_id TEXT")
        await conn.execute("CREATE INDEX IF NOT EXISTS idx_runs_parent ON runs(parent_run_id)")

    @staticmethod
    async def __migrate_v5(conn: Any) -> None:
        """Add the lineage ``value_stored`` marker (PIR-885)."""
        await conn.execute(
            "ALTER TABLE lineage ADD COLUMN IF NOT EXISTS value_stored BOOLEAN NOT NULL DEFAULT TRUE"
        )

    @staticmethod
    async def __migrate_v6(conn: Any) -> None:
        """Add the lineage ``seq`` column: the row's position in its run (PIR-904).

        A run's JSON no longer carries a second copy of its lineage; it is
        read from ``lineage`` in ``seq`` order.  Older runs keep theirs inline.
        """
        await conn.execute("ALTER TABLE lineage ADD COLUMN IF NOT EXISTS seq INTEGER")

    async def record_run(self, result: RunResult) -> None:
        """Persist a run result and all associated lineage records.

        All writes execute inside a single transaction; the run row and
        every lineage/input row are committed atomically.

        Args:
            result: A ``RunResult`` instance to persist.
        """
        import json

        await self._ensure_init()
        # The run row holds everything but the lineage, which lives once, in
        # ``lineage`` with its position as ``seq`` (PIR-904).
        run_json, *lineage_json = await RunRecordJson.dumps_off_loop(
            [result.model_copy(update={"lineage": []}), *result.lineage]
        )
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            async with conn.transaction():
                await conn.execute(
                    """INSERT INTO runs
                       (run_id, succeeded, started_at, finished_at, dispatcher,
                        actor, trigger, environment_json, runtime_info_json,
                        parent_run_id, parent_knot_id, payload_json)
                       VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12::jsonb)
                       ON CONFLICT (run_id) DO UPDATE SET
                         succeeded = EXCLUDED.succeeded,
                         started_at = EXCLUDED.started_at,
                         finished_at = EXCLUDED.finished_at,
                         dispatcher = EXCLUDED.dispatcher,
                         actor = EXCLUDED.actor,
                         trigger = EXCLUDED.trigger,
                         environment_json = EXCLUDED.environment_json,
                         runtime_info_json = EXCLUDED.runtime_info_json,
                         parent_run_id = EXCLUDED.parent_run_id,
                         parent_knot_id = EXCLUDED.parent_knot_id,
                         payload_json = EXCLUDED.payload_json""",
                    result.run_id,
                    result.succeeded,
                    result.started_at,
                    result.finished_at,
                    result.dispatcher,
                    result.actor,
                    result.trigger,
                    json.dumps(result.environment),
                    json.dumps(result.runtime_info),
                    result.parent_run_id,
                    result.parent_knot_id,
                    run_json,
                )
                if result.lineage:
                    await conn.executemany(
                        """INSERT INTO lineage
                           (run_id, knot_id, knot_class, knot_config_hash, output_hash,
                            outcome, error_record_id, skip_reason, dispatcher,
                            started_at, finished_at, value_stored, payload_json, seq)
                           VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11,$12,$13::jsonb,$14)
                           ON CONFLICT (run_id, knot_id) DO UPDATE SET
                             seq = EXCLUDED.seq,
                             output_hash = EXCLUDED.output_hash,
                             value_stored = EXCLUDED.value_stored,
                             outcome = EXCLUDED.outcome,
                             error_record_id = EXCLUDED.error_record_id,
                             skip_reason = EXCLUDED.skip_reason,
                             payload_json = EXCLUDED.payload_json""",
                        [
                            (
                                rec.run_id,
                                rec.knot_id,
                                rec.knot_class,
                                rec.knot_config_hash,
                                rec.output_hash,
                                rec.outcome,
                                rec.error_record_id,
                                rec.skip_reason,
                                rec.dispatcher,
                                rec.started_at,
                                rec.finished_at,
                                rec.value_stored,
                                rec_json,
                                position,
                            )
                            for position, (rec, rec_json) in enumerate(
                                zip(result.lineage, lineage_json, strict=True)
                            )
                        ],
                    )
                    input_rows = [
                        (rec.run_id, rec.knot_id, name, h)
                        for rec in result.lineage
                        for name, h in rec.parent_input_hashes.items()
                    ]
                    if input_rows:
                        await conn.executemany(
                            """INSERT INTO lineage_inputs VALUES ($1,$2,$3,$4)
                               ON CONFLICT (run_id, knot_id, input_name) DO UPDATE SET
                                 input_hash = EXCLUDED.input_hash""",
                            input_rows,
                        )

    async def get_run(self, run_id: str) -> RunResult | None:
        """Fetch a single run by id.

        Args:
            run_id: UUID of the run to retrieve.

        Returns:
            A ``RunResult`` instance, or ``None`` if not found.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            row = await conn.fetchrow("SELECT payload_json FROM runs WHERE run_id = $1", run_id)
        if row is None:
            return None
        return (await self._runs_from_rows([(run_id, row["payload_json"])]))[0]

    async def _runs_from_rows(self, rows: list[tuple[str, str]]) -> list[RunResult]:
        """Parse run rows and attach each one's lineage from the ``lineage`` table.

        A run recorded before ``seq`` existed still carries its lineage in its
        own JSON, and is returned as it was written.
        """
        from pirn.core.run_result import RunResult

        runs = [RunResult.model_validate_json(payload) for _, payload in rows]
        missing = [run.run_id for run in runs if not run.lineage]
        if not missing:
            return runs
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            lineage_rows = await conn.fetch(
                "SELECT run_id, payload_json FROM lineage WHERE run_id = ANY($1::text[]) "
                "ORDER BY run_id, seq",
                missing,
            )
        by_run: dict[str, list[KnotLineage]] = {}
        for lineage_row in lineage_rows:
            by_run.setdefault(lineage_row["run_id"], []).append(
                KnotLineage.model_validate_json(lineage_row["payload_json"])
            )
        return [
            run.model_copy(update={"lineage": by_run[run.run_id]})
            if not run.lineage and run.run_id in by_run
            else run
            for run in runs
        ]

    async def query_lineage_by_output_hash(self, output_hash: str) -> list[KnotLineage]:
        """Return all lineage records whose output matched ``output_hash``.

        Args:
            output_hash: Content hash of the output to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT payload_json FROM lineage WHERE output_hash = $1", output_hash
            )
        return [KnotLineage.model_validate_json(r["payload_json"]) for r in rows]

    async def query_lineage_by_input_hash(self, input_hash: str) -> list[KnotLineage]:
        """Return all lineage records that consumed ``input_hash`` as an input.

        Args:
            input_hash: Content hash of the input to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                """SELECT l.payload_json FROM lineage l
                   JOIN lineage_inputs i ON l.run_id = i.run_id AND l.knot_id = i.knot_id
                   WHERE i.input_hash = $1""",
                input_hash,
            )
        return [KnotLineage.model_validate_json(r["payload_json"]) for r in rows]

    async def query_lineage_by_knot_id(self, knot_id: str) -> list[KnotLineage]:
        """Return all lineage records for a specific knot across all runs.

        Args:
            knot_id: Identifier of the knot whose history is requested.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT payload_json FROM lineage WHERE knot_id = $1", knot_id)
        return [KnotLineage.model_validate_json(r["payload_json"]) for r in rows]

    async def query_latest_lineage_by_knot_id(self, knot_id: str) -> KnotLineage | None:
        """Return the most recently finished lineage record for ``knot_id``.

        Args:
            knot_id: Identifier of the knot whose latest record is requested.

        Returns:
            The record with the greatest ``finished_at``, or ``None`` if
            ``knot_id`` has never run.

        Note:
            ``finished_at`` is its own ``TIMESTAMPTZ`` column, so the database
            does the ordering and the truncation — a single-row fetch
            regardless of how many times ``knot_id`` has run.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT payload_json FROM lineage WHERE knot_id = $1 "
                "ORDER BY finished_at DESC LIMIT 1",
                knot_id,
            )
        return KnotLineage.model_validate_json(row["payload_json"]) if row is not None else None

    async def query_runs_by_actor(self, actor: str) -> list[RunResult]:
        """Return all runs triggered by ``actor``.

        Args:
            actor: Actor string to filter by.

        Returns:
            List of ``RunResult`` objects, possibly empty.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            rows = await conn.fetch("SELECT run_id, payload_json FROM runs WHERE actor = $1", actor)
        return await self._runs_from_rows([(r["run_id"], r["payload_json"]) for r in rows])

    async def children_of(self, run_id: str) -> list[RunResult]:
        """Return all runs whose ``parent_run_id`` matches ``run_id``.

        Args:
            run_id: UUID of the parent run.

        Returns:
            List of ``RunResult`` objects for all child runs, possibly empty.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            rows = await conn.fetch(
                "SELECT run_id, payload_json FROM runs WHERE parent_run_id = $1", run_id
            )
        return await self._runs_from_rows([(r["run_id"], r["payload_json"]) for r in rows])

    async def record_knot_source(self, record: KnotSourceRecord) -> None:
        """Persist a knot source snapshot; no-op if the hash already exists.

        Args:
            record: The ``KnotSourceRecord`` to persist.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO knot_sources (source_hash, source_text, knot_class, pirn_version)
                   VALUES ($1, $2, $3, $4)
                   ON CONFLICT (source_hash) DO NOTHING""",
                record.source_hash,
                record.source_text,
                record.knot_class,
                record.pirn_version,
            )

    async def get_knot_source(self, source_hash: str) -> KnotSourceRecord | None:
        """Fetch a knot source snapshot by content hash.

        Args:
            source_hash: SHA-256 hex digest as stored in ``KnotLineage.source_hash``.

        Returns:
            A ``KnotSourceRecord``, or ``None`` if not found.
        """
        await self._ensure_init()
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT source_hash, source_text, knot_class, pirn_version "
                "FROM knot_sources WHERE source_hash = $1",
                source_hash,
            )
        if row is None:
            return None
        return KnotSourceRecord(
            source_hash=row["source_hash"],
            source_text=row["source_text"],
            knot_class=row["knot_class"],
            pirn_version=row["pirn_version"],
        )

    async def close(self) -> None:
        """Close the connection pool if it was created internally from a DSN."""
        await self._pool.close()
