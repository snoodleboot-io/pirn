"""``SQLiteHistorySecretScrubber`` — scrub a ``SQLiteHistory`` database file."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import ClassVar

from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding
from pirn.security.history_scrub.history_scrub_report import HistoryScrubReport
from pirn.security.history_scrub.history_secret_scrubber import HistorySecretScrubber


class SQLiteHistorySecretScrubber(HistorySecretScrubber):
    """Scrub leaked ``CredentialRef`` secrets from a ``SQLiteHistory`` file.

    The scan and the updates run in one ``BEGIN IMMEDIATE`` transaction, so no
    other writer can change a row between the read and the rewrite. Updates
    run with ``PRAGMA secure_delete=ON``, and after a commit that changed
    anything the file is ``VACUUM``-ed and its WAL checkpointed and truncated:
    an ``UPDATE`` alone leaves the old row bytes in free pages and in the WAL,
    where the secret would still be readable from the file.

    Stop the processes writing to the file first: ``VACUUM`` needs it to
    itself.

    Example::

        report = await SQLiteHistorySecretScrubber(path="pirn.db").run()
        print(report.render())  # dry run: every row and path it would change
        await SQLiteHistorySecretScrubber(path="pirn.db").run(apply=True)
    """

    backend: ClassVar[str] = "sqlite"

    def __init__(self, *, path: str | Path) -> None:
        """Initialise the scrubber.

        Args:
            path: The ``SQLiteHistory`` database file. It must exist; the
                scrubber never creates one.
        """
        self._path = Path(path)

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """See :meth:`HistorySecretScrubber.run`."""
        if not self._path.is_file():
            raise HistoryScrubError(f"no SQLite database at {self._path}", backend=self.backend)
        # mode=rw: never create an empty database at a mistyped path.
        uri = f"{self._path.resolve().as_uri()}?mode=rw"
        with closing(sqlite3.connect(uri, uri=True, isolation_level=None)) as conn:
            report = self._scrub(conn, apply=apply)
            if apply and not report.clean:
                conn.execute("VACUUM")
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        return report

    def _scrub(self, conn: sqlite3.Connection, *, apply: bool) -> HistoryScrubReport:
        """Scan and (when ``apply``) rewrite, inside one transaction."""
        conn.execute("PRAGMA secure_delete=ON")
        conn.execute("BEGIN IMMEDIATE")
        try:
            present = {
                str(row[0])
                for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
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
                    for row in conn.execute(self._select_sql(table, key_columns))
                ]
                scanned[table] = len(rows)
                updates = self._scan(table, rows, findings, unreadable)
                if apply:
                    statement = self._update_sql(table, key_columns)
                    for key, text in updates:
                        conn.execute(statement, (text, *key))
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
