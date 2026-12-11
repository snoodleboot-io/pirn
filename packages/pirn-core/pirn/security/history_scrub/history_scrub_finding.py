"""``HistoryScrubFinding`` — one leaked credential found in one history row."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class HistoryScrubFinding:
    """A value matching the leaked-``CredentialRef`` shape, and where it sits.

    Never carries the secret itself, so a report can be printed or kept.

    Attributes:
        table: The history table, ``"runs"`` or ``"lineage"``.
        row_key: The row's primary key: ``(run_id,)`` for ``runs``,
            ``(run_id, knot_id)`` for ``lineage``.
        path: The JSON path of the value inside the row's ``payload_json``,
            e.g. ``$.outputs.cred`` or ``$.extra.token``.
    """

    table: str
    row_key: tuple[str, ...]
    path: str

    def render(self) -> str:
        """One report line: ``table[key, ...] path``."""
        return f"{self.table}[{', '.join(self.row_key)}] {self.path}"
