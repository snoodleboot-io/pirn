"""``PostgresHistorySecretScrubber`` — scrub a ``PostgresHistory`` database."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pirn.backends.postgres.lazy_pool import LazyPool
from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding
from pirn.security.history_scrub.history_scrub_report import HistoryScrubReport
from pirn.security.history_scrub.history_secret_scrubber import HistorySecretScrubber

if TYPE_CHECKING:
    from asyncpg import Connection, Pool


class PostgresHistorySecretScrubber(HistorySecretScrubber):
    """Scrub leaked ``CredentialRef`` secrets from a ``PostgresHistory`` schema.

    A dry run reads in a ``READ ONLY`` transaction with plain ``SELECT``s: it
    locks no row and is rolled back. With ``apply`` the scan reads every
    ``runs`` and ``lineage`` row ``FOR UPDATE`` and the updates run in the
    same transaction, so a concurrent writer cannot change a row between the
    read and the rewrite. ``payload_json`` is ``JSONB``, so a rewritten row is stored in
    Postgres's own normalised form, as every row already is.

    An ``UPDATE`` leaves the old tuple behind until it is vacuumed, and the
    WAL, replicas, backups and ``pg_dump`` files taken before the scrub still
    hold the secret. Run ``VACUUM (FULL) runs, lineage`` afterwards (it takes
    an exclusive lock), treat older backups as secret, and rotate the
    credential either way.

    Example::

        scrubber = PostgresHistorySecretScrubber(dsn="postgresql://...")
        print((await scrubber.run()).render())
    """

    backend: ClassVar[str] = "postgres"

    def __init__(self, *, pool: Pool | None = None, dsn: str | None = None) -> None:
        """Initialise the scrubber.

        Args:
            pool: An existing asyncpg pool; the caller keeps ownership.
            dsn: A DSN to open a pool from; that pool is closed again after
                :meth:`run`. One of ``pool`` and ``dsn`` is needed.

        Raises:
            TypeError: If neither ``pool`` nor ``dsn`` is given.
        """
        self._pool = LazyPool(pool=pool, dsn=dsn)

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """See :meth:`HistorySecretScrubber.run`."""
        pool = await self._pool.get()
        try:
            async with pool.acquire() as conn:
                transaction = conn.transaction(readonly=not apply)
                await transaction.start()
                try:
                    report = await self._scrub(conn, apply=apply)
                except BaseException:
                    await transaction.rollback()
                    raise
                if apply:
                    await transaction.commit()
                else:
                    await transaction.rollback()
        finally:
            await self._pool.close()
        return report

    async def _scrub(self, conn: Connection, *, apply: bool) -> HistoryScrubReport:
        """Scan and (when ``apply``) rewrite; the caller owns the transaction."""
        for table, _ in self.tables:
            if not await conn.fetchval("SELECT to_regclass($1) IS NOT NULL", table):
                raise HistoryScrubError(
                    f"not a pirn history database: no table {table}", backend=self.backend
                )
        findings: list[HistoryScrubFinding] = []
        unreadable: list[str] = []
        scanned: dict[str, int] = {}
        for table, key_columns in self.tables:
            select = self._select_sql(table, key_columns, "payload_json::text AS payload")
            records = await conn.fetch(f"{select} FOR UPDATE" if apply else select)
            rows = [
                (tuple(str(record[column]) for column in key_columns), record["payload"])
                for record in records
            ]
            scanned[table] = len(rows)
            updates = self._scan(table, rows, findings, unreadable)
            if apply and updates:
                await conn.executemany(
                    self._update_sql(table, key_columns, numbered=True, cast="::jsonb"),
                    [(text, *key) for key, text in updates],
                )
        return HistoryScrubReport(
            backend=self.backend,
            applied=apply,
            rows_scanned=scanned,
            findings=tuple(findings),
            unreadable=tuple(unreadable),
        )
