"""``DuckDBHistorySecretScrubber`` — scrub a ``DuckDBHistory`` database file."""

from __future__ import annotations

import logging
import os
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

    **Dry run** opens the file ``read_only=True``: it takes no write lock and
    cannot change the file.

    **Apply** runs the scan and the updates in one transaction. DuckDB does not
    overwrite the blocks an update frees, so after a ``CHECKPOINT`` the old row
    bytes, secret included, are still in the file. So a commit that changed
    anything is followed by a rewrite: the database is copied into a fresh file
    beside the real one (``ATTACH`` + ``COPY FROM DATABASE``, which carries
    tables, keys and indexes but no free blocks), the fresh file is
    ``fsync``-ed, given the original's mode and (best effort) owner and group,
    and renamed over the original, and the directory is ``fsync``-ed.

    The path is resolved first, so a symlink's *target* is what gets rewritten,
    and a file with more than one hard link is refused: the rename would only
    replace one name, and the other links would keep every old byte. Nothing
    else may have the file open while this runs.

    Example::

        report = await DuckDBHistorySecretScrubber(path="pirn.duckdb").run()
        print(report.render())
    """

    backend: ClassVar[str] = "duckdb"
    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    def __init__(self, *, path: str | Path) -> None:
        """Initialise the scrubber.

        Args:
            path: The ``DuckDBHistory`` database file, or a symlink to it. It
                must exist.

        Raises:
            ImportError: If ``duckdb`` is not installed
                (``pip install "pirn-core[duckdb]"``).
        """
        OptionalDependency.require("duckdb", extra="duckdb")
        self._path = Path(path)

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """See :meth:`HistorySecretScrubber.run`."""
        target = self._path.resolve()
        if not target.is_file():
            raise HistoryScrubError(f"no DuckDB database at {self._path}", backend=self.backend)
        if apply and target.stat().st_nlink > 1:
            raise HistoryScrubError(
                f"{target} has {target.stat().st_nlink} hard links; scrubbing would rewrite "
                "only this name and leave every old byte reachable through the others. Remove "
                "the other links (find <dir> -samefile ...) and re-run. Nothing was changed.",
                backend=self.backend,
            )
        duckdb = OptionalDependency.require("duckdb", extra="duckdb")
        conn: DuckDBPyConnection = duckdb.connect(str(target), read_only=not apply)
        fresh: Path | None = None
        try:
            report = self._scrub(conn, apply=apply)
            if apply and not report.clean:
                conn.execute("CHECKPOINT")
                fresh = self._copy_to_fresh_file(conn, target)
        finally:
            conn.close()
        if fresh is not None:
            self._swap_in(fresh, target)
        return report

    def _copy_to_fresh_file(self, conn: DuckDBPyConnection, target: Path) -> Path:
        """Copy the open database into a new file beside ``target``; return its path."""
        fresh = target.with_name(f"{target.name}.pirn-scrubbed")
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

    def _swap_in(self, fresh: Path, target: Path) -> None:
        """Give ``fresh`` the original's metadata, make it durable, rename it over ``target``."""
        original = target.stat()
        shutil.copymode(target, fresh)
        fresh_stat = fresh.stat()
        if hasattr(os, "chown") and (fresh_stat.st_uid, fresh_stat.st_gid) != (
            original.st_uid,
            original.st_gid,
        ):
            try:
                os.chown(fresh, original.st_uid, original.st_gid)
            except PermissionError:
                # Only root may give a file away; the scrub itself is done.
                self._logger.warning(
                    "pirn-scrub-history: could not give %s back its owner %s:%s",
                    target,
                    original.st_uid,
                    original.st_gid,
                )
        with fresh.open("rb+") as handle:
            os.fsync(handle.fileno())
        fresh.replace(target)
        self._fsync_directory(target.parent)

    @staticmethod
    def _fsync_directory(directory: Path) -> None:
        """Make the rename durable; a no-op where directories cannot be opened (Windows)."""
        flag = getattr(os, "O_DIRECTORY", None)
        if flag is None:
            return
        descriptor = os.open(directory, os.O_RDONLY | flag)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)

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
