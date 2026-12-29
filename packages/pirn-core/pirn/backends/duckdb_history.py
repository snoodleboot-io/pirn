"""DuckDB backend.

Provides ``DuckDBHistory`` — a ``RunHistory`` backed by DuckDB.  DuckDB
is an OLAP database: it's optimised for analytical queries over the
history (range scans, aggregations, joins across many runs).  Lineage
queries are exactly that workload.

DuckDB is *not* the right backend for the ``TapestryStore`` (which
needs single-row OLTP writes on every knot registration).  Use
``SQLiteStore`` or ``PostgresStore`` for that and pair it with
``DuckDBHistory`` for the lineage analytics.

Schema mirrors the SQLite history; the differences are in which
queries are fast (DuckDB's column-store wins on
``query_lineage_by_class`` style scans across many runs).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from pirn.backends.base.run_history import RunHistory
from pirn.backends.base.run_record_json import RunRecordJson
from pirn.core.knot_lineage import KnotLineage
from pirn.core.knot_source_record import KnotSourceRecord
from pirn.core.optional_dependency import OptionalDependency

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection

    from pirn.core.run_result import RunResult


class DuckDBHistory(RunHistory):
    """``RunHistory`` backed by DuckDB.

    Provide either an existing connection or a path; ``:memory:`` for
    transient analytics, a file path for durable history.
    """

    __ddl = """
CREATE TABLE IF NOT EXISTS runs (
    run_id VARCHAR PRIMARY KEY,
    succeeded BOOLEAN NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP NOT NULL,
    dispatcher VARCHAR NOT NULL,
    actor VARCHAR,
    trigger VARCHAR,
    environment_json VARCHAR,
    runtime_info_json VARCHAR,
    payload_json VARCHAR NOT NULL
);
ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_run_id VARCHAR;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS parent_knot_id VARCHAR;
CREATE INDEX IF NOT EXISTS idx_runs_parent ON runs(parent_run_id);
CREATE TABLE IF NOT EXISTS lineage (
    run_id VARCHAR NOT NULL,
    knot_id VARCHAR NOT NULL,
    knot_class VARCHAR NOT NULL,
    knot_config_hash VARCHAR NOT NULL,
    output_hash VARCHAR,
    outcome VARCHAR NOT NULL,
    error_record_id VARCHAR,
    skip_reason VARCHAR,
    dispatcher VARCHAR NOT NULL,
    started_at TIMESTAMP NOT NULL,
    finished_at TIMESTAMP NOT NULL,
    payload_json VARCHAR NOT NULL,
    PRIMARY KEY (run_id, knot_id)
);
ALTER TABLE lineage ADD COLUMN IF NOT EXISTS value_stored BOOLEAN DEFAULT TRUE;
ALTER TABLE lineage ADD COLUMN IF NOT EXISTS seq INTEGER;
CREATE TABLE IF NOT EXISTS lineage_inputs (
    run_id VARCHAR NOT NULL,
    knot_id VARCHAR NOT NULL,
    input_name VARCHAR NOT NULL,
    input_hash VARCHAR NOT NULL,
    PRIMARY KEY (run_id, knot_id, input_name)
);
CREATE TABLE IF NOT EXISTS knot_sources (
    source_hash VARCHAR PRIMARY KEY,
    source_text VARCHAR NOT NULL,
    knot_class VARCHAR NOT NULL,
    pirn_version VARCHAR NOT NULL
);
"""

    def __init__(
        self, *, path: str = ":memory:", connection: DuckDBPyConnection | None = None
    ) -> None:
        """Initialise the history store.

        Args:
            path: File path for the DuckDB database, or ``":memory:"`` for a
                transient in-process store.  Ignored when ``connection`` is
                provided.
            connection: An existing ``duckdb.DuckDBPyConnection`` to reuse.

        Raises:
            ImportError: If the ``duckdb`` package is not installed.  Install
                with ``pip install "pirn-core[duckdb]"``.
        """
        duckdb = OptionalDependency.require("duckdb", extra="duckdb")

        self._path = path
        self._conn: DuckDBPyConnection = connection or duckdb.connect(path)
        self._initialized = False

    def _ensure_init(self) -> None:
        """Create history tables on first call; subsequent calls are no-ops."""
        if self._initialized:
            return
        self._conn.execute(DuckDBHistory.__ddl)
        self._initialized = True

    async def record_run(self, result: RunResult) -> None:
        """Persist a run result and all associated lineage records.

        Args:
            result: A ``RunResult`` instance to persist.
        """
        import json

        self._ensure_init()
        # The run row holds everything but the lineage, which lives once, in
        # ``lineage`` with its position as ``seq`` (PIR-904).
        run_json, *lineage_json = await RunRecordJson.dumps_off_loop(
            [result.model_copy(update={"lineage": []}), *result.lineage]
        )
        self._conn.execute(
            """INSERT OR REPLACE INTO runs
               (run_id, succeeded, started_at, finished_at, dispatcher,
                actor, trigger, environment_json, runtime_info_json,
                parent_run_id, parent_knot_id, payload_json)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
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
            ),
        )
        for position, (rec, rec_json) in enumerate(zip(result.lineage, lineage_json, strict=True)):
            self._conn.execute(
                """INSERT OR REPLACE INTO lineage
                   (run_id, knot_id, knot_class, knot_config_hash, output_hash,
                    outcome, error_record_id, skip_reason, dispatcher,
                    started_at, finished_at, value_stored, payload_json, seq)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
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
                ),
            )
            for input_name, input_hash in rec.parent_input_hashes.items():
                self._conn.execute(
                    "INSERT OR REPLACE INTO lineage_inputs VALUES (?, ?, ?, ?)",
                    (rec.run_id, rec.knot_id, input_name, input_hash),
                )

    async def get_run(self, run_id: str) -> RunResult | None:
        """Fetch a single run by id.

        Args:
            run_id: UUID of the run to retrieve.

        Returns:
            A ``RunResult`` instance, or ``None`` if not found.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT payload_json FROM runs WHERE run_id = ?", (run_id,)
        ).fetchall()
        if not rows:
            return None
        return self._run_from_row(run_id, rows[0][0])

    def _run_from_row(self, run_id: str, payload_json: str) -> RunResult:
        """Parse a run row and attach its lineage from the ``lineage`` table.

        A run recorded before ``seq`` existed still carries its lineage in its
        own JSON, and is returned as it was written.
        """
        from pirn.core.run_result import RunResult

        run = RunResult.model_validate_json(payload_json)
        if run.lineage:
            return run
        rows = self._conn.execute(
            "SELECT payload_json FROM lineage WHERE run_id = ? ORDER BY seq", (run_id,)
        ).fetchall()
        lineage = [KnotLineage.model_validate_json(row[0]) for row in rows]
        return run.model_copy(update={"lineage": lineage}) if lineage else run

    async def query_lineage_by_output_hash(self, output_hash: str) -> list[KnotLineage]:
        """Return all lineage records whose output matched ``output_hash``.

        Args:
            output_hash: Content hash of the output to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT payload_json FROM lineage WHERE output_hash = ?",
            (output_hash,),
        ).fetchall()
        return [KnotLineage.model_validate_json(row[0]) for row in rows]

    async def query_lineage_by_input_hash(self, input_hash: str) -> list[KnotLineage]:
        """Return all lineage records that consumed ``input_hash`` as an input.

        Args:
            input_hash: Content hash of the input to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        self._ensure_init()
        rows = self._conn.execute(
            """SELECT l.payload_json FROM lineage l
               JOIN lineage_inputs i
                 ON l.run_id = i.run_id AND l.knot_id = i.knot_id
               WHERE i.input_hash = ?""",
            (input_hash,),
        ).fetchall()
        return [KnotLineage.model_validate_json(row[0]) for row in rows]

    async def query_lineage_by_knot_id(self, knot_id: str) -> list[KnotLineage]:
        """Return all lineage records for a specific knot across all runs.

        Args:
            knot_id: Identifier of the knot whose history is requested.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT payload_json FROM lineage WHERE knot_id = ?", (knot_id,)
        ).fetchall()
        return [KnotLineage.model_validate_json(row[0]) for row in rows]

    async def query_latest_lineage_by_knot_id(self, knot_id: str) -> KnotLineage | None:
        """Return the most recently finished lineage record for ``knot_id``.

        Args:
            knot_id: Identifier of the knot whose latest record is requested.

        Returns:
            The record with the greatest ``finished_at``, or ``None`` if
            ``knot_id`` has never run.

        Note:
            ``finished_at`` is its own ``TIMESTAMP`` column, so the database
            does the ordering and the truncation — a single-row fetch
            regardless of how many times ``knot_id`` has run.
        """
        self._ensure_init()
        row = self._conn.execute(
            "SELECT payload_json FROM lineage WHERE knot_id = ? ORDER BY finished_at DESC LIMIT 1",
            (knot_id,),
        ).fetchone()
        return KnotLineage.model_validate_json(row[0]) if row is not None else None

    # --------------- DuckDB-specific analytical methods -----------------

    async def query_lineage_by_class(self, knot_class: str) -> list[KnotLineage]:
        """All lineage records for a given knot class across all runs.

        Specific to DuckDB because it's an analytical query that benefits
        from columnar storage.  Other RunHistory backends may not
        implement this; check ``hasattr`` before calling, or rely on
        ``query_lineage_by_knot_id`` for portable access.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT payload_json FROM lineage WHERE knot_class = ?",
            (knot_class,),
        ).fetchall()
        return [KnotLineage.model_validate_json(row[0]) for row in rows]

    async def query_runs_by_actor(self, actor: str) -> list[RunResult]:
        """Return all runs triggered by ``actor``.

        Args:
            actor: Actor string to filter by.

        Returns:
            List of ``RunResult`` objects, possibly empty.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT run_id, payload_json FROM runs WHERE actor = ?", (actor,)
        ).fetchall()
        return [self._run_from_row(row[0], row[1]) for row in rows]

    async def children_of(self, run_id: str) -> list[RunResult]:
        """Return all runs whose ``parent_run_id`` matches ``run_id``.

        Args:
            run_id: UUID of the parent run.

        Returns:
            List of ``RunResult`` objects for all child runs, possibly empty.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT run_id, payload_json FROM runs WHERE parent_run_id = ?", (run_id,)
        ).fetchall()
        return [self._run_from_row(row[0], row[1]) for row in rows]

    async def run_count(self) -> int:
        """Total number of recorded runs."""
        self._ensure_init()
        rows = self._conn.execute("SELECT COUNT(*) FROM runs").fetchall()
        return int(rows[0][0])

    async def record_knot_source(self, record: KnotSourceRecord) -> None:
        """Persist a knot source snapshot; no-op if the hash already exists.

        Args:
            record: The ``KnotSourceRecord`` to persist.
        """
        self._ensure_init()
        self._conn.execute(
            """INSERT INTO knot_sources (source_hash, source_text, knot_class, pirn_version)
               VALUES (?, ?, ?, ?)
               ON CONFLICT (source_hash) DO NOTHING""",
            (record.source_hash, record.source_text, record.knot_class, record.pirn_version),
        )

    async def get_knot_source(self, source_hash: str) -> KnotSourceRecord | None:
        """Fetch a knot source snapshot by content hash.

        Args:
            source_hash: SHA-256 hex digest as stored in ``KnotLineage.source_hash``.

        Returns:
            A ``KnotSourceRecord``, or ``None`` if not found.
        """
        self._ensure_init()
        rows = self._conn.execute(
            "SELECT source_hash, source_text, knot_class, pirn_version "
            "FROM knot_sources WHERE source_hash = ?",
            (source_hash,),
        ).fetchall()
        if not rows:
            return None
        return KnotSourceRecord(
            source_hash=rows[0][0],
            source_text=rows[0][1],
            knot_class=rows[0][2],
            pirn_version=rows[0][3],
        )

    def close(self) -> None:
        """Close the underlying DuckDB connection."""
        self._conn.close()
