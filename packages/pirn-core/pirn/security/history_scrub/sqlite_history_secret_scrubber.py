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

    **Dry run** opens the file read-only (``mode=ro``) and reads in a deferred
    transaction: it takes no write lock and cannot change the file.

    **Apply** needs the file to itself, and enforces that rather than trusting
    it: it sets ``PRAGMA locking_mode=EXCLUSIVE`` and opens a ``BEGIN
    EXCLUSIVE`` transaction, which fails while any other connection has the
    file open (a reader holding a snapshot included), and then keeps every
    other connection out until it closes. The scan and the updates run in that
    transaction with ``secure_delete=ON``. After a commit that changed
    anything, the file is ``VACUUM``-ed and the WAL checkpointed with
    ``TRUNCATE``: an ``UPDATE`` alone leaves the old row bytes in free pages
    and in the WAL. The checkpoint's ``(busy, log, checkpointed)`` result is
    checked, and an incomplete checkpoint is an error, never a silent success.

    Example::

        report = await SQLiteHistorySecretScrubber(path="pirn.db").run()
        print(report.render())  # dry run: every row and path it would change
        await SQLiteHistorySecretScrubber(path="pirn.db").run(apply=True)
    """

    backend: ClassVar[str] = "sqlite"

    def __init__(self, *, path: str | Path, busy_timeout: float = 5.0) -> None:
        """Initialise the scrubber.

        Args:
            path: The ``SQLiteHistory`` database file. It must exist; the
                scrubber never creates one.
            busy_timeout: Seconds to wait for another connection to let go of
                the file before giving up.
        """
        self._path = Path(path)
        self._busy_timeout = busy_timeout

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """See :meth:`HistorySecretScrubber.run`."""
        if not self._path.is_file():
            raise HistoryScrubError(f"no SQLite database at {self._path}", backend=self.backend)
        # Never create a database at a mistyped path; a dry run never writes.
        uri = f"{self._path.resolve().as_uri()}?mode={'rw' if apply else 'ro'}"
        with closing(
            sqlite3.connect(uri, uri=True, isolation_level=None, timeout=self._busy_timeout)
        ) as conn:
            if apply:
                self._lock_exclusively(conn)
            report = self._scrub(conn, apply=apply)
            if apply and not report.clean:
                self._purge_old_bytes(conn)
        return report

    def _lock_exclusively(self, conn: sqlite3.Connection) -> None:
        """Take the file for this connection alone, or refuse."""
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")
        conn.execute("PRAGMA secure_delete=ON")
        try:
            conn.execute("BEGIN EXCLUSIVE")
            conn.execute("COMMIT")
        except sqlite3.OperationalError as exc:
            raise HistoryScrubError(
                f"{self._path} is in use by another connection ({exc}); stop every process "
                "that has it open (pirn, sqlite3 shells, readers) and re-run. Nothing was changed.",
                backend=self.backend,
            ) from None

    def _purge_old_bytes(self, conn: sqlite3.Connection) -> None:
        """``VACUUM``, then a checked ``wal_checkpoint(TRUNCATE)``."""
        conn.execute("VACUUM")
        row = conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        busy, log, checkpointed = (int(part) for part in row) if row is not None else (1, 0, 0)
        # Not in WAL mode: (0, -1, -1). Truncated: (0, 0, 0).
        if busy or log != checkpointed:
            raise HistoryScrubError(
                f"the redacted rows of {self._path} are committed, but the WAL checkpoint did "
                f"not complete (busy={busy}, log={log}, checkpointed={checkpointed}): the old "
                "row bytes may still be in the file. Stop every process that has it open and "
                f"run: sqlite3 {self._path} 'VACUUM; PRAGMA wal_checkpoint(TRUNCATE);'",
                backend=self.backend,
            )

    def _scrub(self, conn: sqlite3.Connection, *, apply: bool) -> HistoryScrubReport:
        """Scan and (when ``apply``) rewrite, inside one transaction."""
        conn.execute("BEGIN EXCLUSIVE" if apply else "BEGIN")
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
