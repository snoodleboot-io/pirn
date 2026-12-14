"""``HistorySecretScrubber`` — the backend-independent half of a history scrub."""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import ClassVar

from pirn.security.history_scrub.credential_shape_redactor import CredentialShapeRedactor
from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding
from pirn.security.history_scrub.history_scrub_report import HistoryScrubReport


class HistorySecretScrubber:
    """Re-encode a history's rows without the secrets PIR-878 stopped writing.

    Every pirn ``RunHistory`` keeps two JSON columns that could hold a leaked
    ``CredentialRef``: ``runs.payload_json`` (the whole ``RunResult``: outputs,
    status events, embedded lineage) and ``lineage.payload_json`` (one
    ``KnotLineage``, with its ``extra``). The other JSON-ish columns
    (``environment_json``, ``runtime_info_json``) are ``dict[str, str]`` and
    could never hold one. A subclass reads those two columns for its backend
    and hands each row to :meth:`_scan`, which applies
    :class:`CredentialShapeRedactor`.

    The contract every backend keeps:

    * **Dry run by default.** ``run()`` reads and reports; only
      ``run(apply=True)`` writes.
    * **Transactional.** All reads and writes of one run happen in one
      transaction, committed only when every update succeeded. A dry run
      rolls back.
    * **Idempotent.** The replacement does not match the heuristic, so a
      second run finds nothing and writes nothing.
    * **Only matched rows are written.** A row with no match is not touched,
      byte for byte. A matched row is re-encoded as compact UTF-8 JSON (the
      format ``RunRecordJson`` writes); its other values are unchanged.
    * **Unreadable rows are reported, not guessed at.**

    Subclasses implement :meth:`run`.
    """

    #: Backend name used in reports.
    backend: ClassVar[str] = "history"
    #: Each scanned table and its primary-key columns, identical on every backend.
    tables: ClassVar[tuple[tuple[str, tuple[str, ...]], ...]] = (
        ("runs", ("run_id",)),
        ("lineage", ("run_id", "knot_id")),
    )

    async def run(self, *, apply: bool = False) -> HistoryScrubReport:
        """Scan every row, and write the redacted ones when ``apply`` is set.

        Args:
            apply: Write the redacted rows. ``False`` (the default) is a dry
                run that changes nothing.

        Returns:
            What was found, and whether it was written.

        Raises:
            HistoryScrubError: If the target is not a pirn history database.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement run()")

    @staticmethod
    def _select_sql(table: str, key_columns: tuple[str, ...], payload: str = "payload_json") -> str:
        """``SELECT <keys>, <payload> FROM <table> ORDER BY <keys>``.

        ``table`` and ``key_columns`` only ever come from :attr:`tables`.
        """
        keys = ", ".join(key_columns)
        return f"SELECT {keys}, {payload} FROM {table} ORDER BY {keys}"

    @staticmethod
    def _update_sql(
        table: str, key_columns: tuple[str, ...], *, numbered: bool = False, cast: str = ""
    ) -> str:
        """``UPDATE <table> SET payload_json = ? WHERE <key> = ? AND ...``.

        Args:
            table: A table from :attr:`tables`.
            key_columns: Its primary-key columns.
            numbered: Use ``$1, $2, ...`` placeholders (asyncpg) instead of ``?``.
            cast: Appended to the payload placeholder, e.g. ``"::jsonb"``.

        Returns:
            The statement; its parameters are the payload, then the key values.
        """
        marks = [f"${n}" if numbered else "?" for n in range(1, len(key_columns) + 2)]
        where = " AND ".join(
            f"{column} = {mark}" for column, mark in zip(key_columns, marks[1:], strict=True)
        )
        return f"UPDATE {table} SET payload_json = {marks[0]}{cast} WHERE {where}"

    @staticmethod
    def _scan(
        table: str,
        rows: Iterable[tuple[tuple[str, ...], object]],
        findings: list[HistoryScrubFinding],
        unreadable: list[str],
    ) -> list[tuple[tuple[str, ...], str]]:
        """Redact each row of ``table``; return the rows that changed.

        Args:
            table: The table the rows came from.
            rows: ``(primary key, payload_json text)`` per row.
            findings: Appended with one finding per match.
            unreadable: Appended with each row whose payload is not JSON.

        Returns:
            ``(primary key, re-encoded payload_json)`` for every row holding
            at least one match.
        """
        updates: list[tuple[tuple[str, ...], str]] = []
        for key, raw in rows:
            text = raw.decode("utf-8") if isinstance(raw, bytes) else raw
            try:
                document: object = json.loads(text) if isinstance(text, str) else None
            except ValueError:
                document = None
            if document is None:
                unreadable.append(f"{table}[{', '.join(key)}]")
                continue
            redacted, paths = CredentialShapeRedactor.redact(document)
            if not paths:
                continue
            findings.extend(HistoryScrubFinding(table, key, path) for path in paths)
            updates.append((key, json.dumps(redacted, ensure_ascii=False, separators=(",", ":"))))
        return updates
