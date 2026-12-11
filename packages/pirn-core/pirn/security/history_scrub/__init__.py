"""Scrub ``CredentialRef`` secrets out of history databases written before PIR-878.

Each class lives in its own module; this package re-exports nothing (house
convention, enforced by ``scripts/check_no_import_forwarding.py``). Start from
``pirn.security.history_scrub.history_secret_scrub_cli.HistorySecretScrubCli``
(the ``pirn-scrub-history`` console script) or from one of the backend
scrubbers, e.g.
``pirn.security.history_scrub.sqlite_history_secret_scrubber.SQLiteHistorySecretScrubber``.
"""
