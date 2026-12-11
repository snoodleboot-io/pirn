"""CLI entry point for ``pirn-scrub-history``."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from typing import ClassVar

from pirn.security.history_scrub.duckdb_history_secret_scrubber import (
    DuckDBHistorySecretScrubber,
)
from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from pirn.security.history_scrub.history_secret_scrubber import HistorySecretScrubber
from pirn.security.history_scrub.postgres_history_secret_scrubber import (
    PostgresHistorySecretScrubber,
)
from pirn.security.history_scrub.sqlite_history_secret_scrubber import (
    SQLiteHistorySecretScrubber,
)


class HistorySecretScrubCli:
    """Implementation of the ``pirn-scrub-history`` console script (PIR-888).

    ``pirn-scrub-history {sqlite,duckdb,postgres} TARGET [--apply]``

    ``TARGET`` is the database file for ``sqlite``/``duckdb`` and a DSN for
    ``postgres`` (or ``-`` to read the DSN from ``PIRN_SCRUB_POSTGRES_DSN``, so
    it stays out of the shell history and the process list).

    Without ``--apply`` it is a dry run: it prints every row and JSON path it
    would redact, with counts, and writes nothing. Exit codes:

    * ``0`` — nothing to redact, or ``--apply`` redacted everything it found;
    * ``1`` — dry run found leaked credentials (so it doubles as a detector in
      a script or CI job);
    * ``2`` — the target is not a pirn history database, or could not be opened.
    """

    #: Environment variable ``postgres -`` reads its DSN from.
    dsn_env: ClassVar[str] = "PIRN_SCRUB_POSTGRES_DSN"

    def run(self, argv: list[str] | None = None) -> int:
        """Parse ``argv``, scrub, print the report, return the exit code."""
        parser = argparse.ArgumentParser(
            prog="pirn-scrub-history",
            description=(
                "Find and redact CredentialRef secrets that pirn history backends wrote "
                "in plaintext before PIR-878. Dry run unless --apply is given."
            ),
        )
        parser.add_argument("backend", choices=("sqlite", "duckdb", "postgres"))
        parser.add_argument(
            "target",
            help=f"database file (sqlite, duckdb) or DSN (postgres; '-' reads ${self.dsn_env})",
        )
        parser.add_argument(
            "--apply",
            action="store_true",
            help="write the redacted rows (default: dry run, report only)",
        )
        args = parser.parse_args(argv)
        try:
            scrubber = self._scrubber(str(args.backend), str(args.target))
            report = asyncio.run(scrubber.run(apply=bool(args.apply)))
        except (HistoryScrubError, ImportError, OSError) as exc:
            print(f"pirn-scrub-history: {exc}", file=sys.stderr)
            return 2
        print(report.render())
        return 1 if not report.applied and not report.clean else 0

    def _scrubber(self, backend: str, target: str) -> HistorySecretScrubber:
        """The scrubber for ``backend`` pointed at ``target``."""
        if backend == "sqlite":
            return SQLiteHistorySecretScrubber(path=target)
        if backend == "duckdb":
            return DuckDBHistorySecretScrubber(path=target)
        dsn = target
        if target == "-":
            dsn = os.environ.get(self.dsn_env, "")
            if not dsn:
                raise HistoryScrubError(f"${self.dsn_env} is not set", backend=backend)
        return PostgresHistorySecretScrubber(dsn=dsn)

    @staticmethod
    def main(argv: list[str] | None = None) -> int:
        """Console-script entry point — thin wrapper around :meth:`run`."""
        return HistorySecretScrubCli().run(argv)


if __name__ == "__main__":
    sys.exit(HistorySecretScrubCli.main())
