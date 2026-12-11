"""``DuckDBHistorySecretScrubber`` — scrub a ``DuckDBHistory`` database file."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar

from pirn.core.optional_dependency import OptionalDependency
from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding
from pirn.security.history_scrub.history_scrub_report import HistoryScrubReport
from pirn.security.history_scrub.history_secret_scrubber import HistorySecretScrubber

if TYPE_CHECKING:
    from duckdb import DuckDBPyConnection


class DuckDBHistorySecretScrubber(HistorySecretScrubber):
    """Scrub leaked ``CredentialRef`` secrets from a ``DuckDBHistory`` file.

    The scan and the updates run in one transaction. DuckDB does not overwrite
    the blocks an update frees, so after a ``CHECKPOINT`` the old row bytes,
    secret included, are still in the file until DuckDB happens to reuse them.
    So a commit that changed anything is followed by a rewrite: the database
    is copied into a fresh file (``ATTACH`` + ``COPY FROM DATABASE``, which
    carries tables, keys and indexes but no free blocks), and the fresh file
    replaces the original, keeping its permissions. Nothing else may have the
    file open while this runs.

    Example::

        report = await DuckDBHistorySecretScrubber(path="pirn.duckdb").run()
        print(report.render())
    """

    backend: ClassVar[str] = "duckdb"

    def __init__(self, *, path: str | Path) -> None:
        """Initialise the scrubber.

        Args:
            path: The ``DuckDBHistory`` database file. It must exist.

        Raises:
            ImportError: If ``duckdb`` is not installed
                (``pip install "pirn-core[duckdb]"``).
        """
        OptionalDependency.require("duckdb", extra="duckdb")
        self._path = Path(path)

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """See :meth:`HistorySecretScrubber.run`."""
        if not self._path.is_file():
            raise HistoryScrubError(f"no DuckDB database at {self._path}", backend=self.backend)
        duckdb = OptionalDependency.require("duckdb", extra="duckdb")
        conn: DuckDBPyConnection = duckdb.connect(str(self._path))
        fresh: Path | None = None
        try:
            report = self._scrub(conn, apply=apply)
            if apply and not report.clean:
                conn.execute("CHECKPOINT")
                fresh = self._copy_to_fresh_file(conn)
        finally:
            conn.close()
        if fresh is not None:
            shutil.copymode(self._path, fresh)
            fresh.replace(self._path)
        return report

    def _copy_to_fresh_file(self, conn: DuckDBPyConnection) -> Path:
        """Copy the open database into a new file beside it; return its path."""
        fresh = self._path.with_name(f"{self._path.name}.pirn-scrubbed")
        fresh.unlink(missing_ok=True)
        row = conn.execute("SELECT current_database()").fetchone()
        name = str(row[0]) if row is not None else ""
        # ATTACH takes no bound parameters: quote the path and the name as SQL literals.
        literal = str(fresh).replace("'", "''")
        identifier = name.replace('"', '""')
        conn.execute(f"ATTACH '{literal}' AS pirn_scrubbed")
        try:
            conn.execute(f'COPY FROM DATABASE "{identifier}" TO pirn_scrubbed')
        except BaseException:
            conn.execute("DETACH pirn_scrubbed")
            fresh.unlink(missing_ok=True)
            raise
        conn.execute("DETACH pirn_scrubbed")
        return fresh

    def _scrub(self, conn: DuckDBPyConnection, *, apply: bool) -> HistoryScrubReport:
        """Scan and (when ``apply``) rewrite, inside one transaction."""
        conn.execute("BEGIN TRANSACTION")
        try:
            present = {
                str(row[0])
                for row in conn.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = current_schema()"
                ).fetchall()
            }
            missing = [table for table, _ in self.tables if table not in present]
            if missing:
                raise HistoryScrubError(
                    f"{self._path} is not a pirn history database: no table {', '.join(missing)}",
                    backend=self.backend,
                )
            findings: list[HistoryScrubFinding] = []
            unreadable: list[str] = []
            scanned: dict[str, int] = {}
            for table, key_columns in self.tables:
                rows = [
                    (tuple(str(part) for part in row[:-1]), row[-1])
                    for row in conn.execute(self._select_sql(table, key_columns)).fetchall()
                ]
                scanned[table] = len(rows)
                updates = self._scan(table, rows, findings, unreadable)
                if apply:
                    statement = self._update_sql(table, key_columns)
                    for key, text in updates:
                        conn.execute(statement, [text, *key])
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT" if apply else "ROLLBACK")
        return HistoryScrubReport(
            backend=self.backend,
            applied=apply,
            rows_scanned=scanned,
            findings=tuple(findings),
            unreadable=tuple(unreadable),
        )
