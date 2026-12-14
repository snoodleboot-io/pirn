"""CLI entry point for ``pirn-scrub-history``."""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sqlite3
import sys
import urllib.parse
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
    * ``2`` — the target is not a pirn history database, could not be opened
      or locked, or a driver reported an error. The message never contains
      the DSN or a password.

    A clean scan means no leaked ``CredentialRef``. It does **not** mean no
    other audit-excluded field leaked (PHI such as ``patient_id``); the
    report says so (PIR-889).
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
        backend = str(args.backend)
        target = str(args.target)
        try:
            target = self._resolve_target(backend, target)
            scrubber = self._scrubber(backend, target)
            report = asyncio.run(scrubber.run(apply=bool(args.apply)))
        except Exception as exc:
            if not isinstance(exc, self._expected_errors()):
                raise
            # Exit 2, never 1: a detection script reads 1 as "leaks found".
            message = self._safe_message(exc, target if backend == "postgres" else "")
            print(f"pirn-scrub-history: {type(exc).__name__}: {message}", file=sys.stderr)
            return 2
        print(report.render())
        return 1 if not report.applied and not report.clean else 0

    @staticmethod
    def _expected_errors() -> tuple[type[BaseException], ...]:
        """Errors that mean "could not scrub this target", from pirn and every driver.

        A driver's errors are named only once its module is loaded, which a
        scrubber does lazily, so the tuple is built when an error is caught.
        """
        errors: list[type[BaseException]] = [
            HistoryScrubError,
            ImportError,
            OSError,
            ValueError,  # asyncpg reports a malformed DSN as a bare ValueError
            sqlite3.Error,
        ]
        for module, names in (
            ("duckdb", ("Error",)),
            ("asyncpg", ("PostgresError", "InterfaceError")),
        ):
            loaded = sys.modules.get(module)
            for name in names:
                error: object = getattr(
                    loaded, name, None
                )  # the driver is optional: its classes cannot be imported by name here
                if isinstance(error, type) and issubclass(error, BaseException):
                    errors.append(error)
        return tuple(errors)

    @staticmethod
    def _safe_message(exc: BaseException, dsn: str) -> str:
        """``str(exc)`` without the DSN, its password, or any ``user:password@``."""
        text = str(exc)
        if dsn:
            password = urllib.parse.urlsplit(dsn).password if "://" in dsn else None
            text = text.replace(dsn, "<dsn>")
            if password:
                text = text.replace(password, "<redacted>")
        text = re.sub(r"(://)[^@/\s]+@", r"\1<redacted>@", text)
        return re.sub(r"(password\s*=\s*)\S+", r"\1<redacted>", text, flags=re.IGNORECASE)

    def _resolve_target(self, backend: str, target: str) -> str:
        """``target``, or for ``postgres -`` the DSN from :attr:`dsn_env`."""
        if backend != "postgres" or target != "-":
            return target
        dsn = os.environ.get(self.dsn_env, "")
        if not dsn:
            raise HistoryScrubError(f"${self.dsn_env} is not set", backend=backend)
        return dsn

    def _scrubber(self, backend: str, target: str) -> HistorySecretScrubber:
        """The scrubber for ``backend`` pointed at ``target``."""
        if backend == "sqlite":
            return SQLiteHistorySecretScrubber(path=target)
        if backend == "duckdb":
            return DuckDBHistorySecretScrubber(path=target)
        return PostgresHistorySecretScrubber(dsn=target)

    @staticmethod
    def main(argv: list[str] | None = None) -> int:
        """Console-script entry point — thin wrapper around :meth:`run`."""
        return HistorySecretScrubCli().run(argv)


if __name__ == "__main__":
    sys.exit(HistorySecretScrubCli.main())
