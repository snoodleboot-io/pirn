"""``HistoryScrubReport`` — what a scrub found, and whether it wrote anything."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import ClassVar

from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding


@dataclass(frozen=True)
class HistoryScrubReport:
    """The outcome of one :class:`HistorySecretScrubber` run.

    Attributes:
        backend: ``"sqlite"``, ``"duckdb"`` or ``"postgres"``.
        applied: ``True`` when the redacted rows were written (``apply=True``);
            ``False`` for a dry run, which writes nothing.
        rows_scanned: Rows read, per table.
        findings: Every match, in table then row order. A row with several
            leaked values contributes one finding per value.
        unreadable: Rows whose ``payload_json`` is not JSON, as
            ``table[key, ...]``. They are left untouched and reported, never
            guessed at.
    """

    backend: str
    applied: bool
    rows_scanned: dict[str, int] = field(default_factory=dict[str, int])
    findings: tuple[HistoryScrubFinding, ...] = ()
    unreadable: tuple[str, ...] = ()

    @property
    def rows_to_change(self) -> int:
        """Distinct rows holding at least one match."""
        return len({(f.table, f.row_key) for f in self.findings})

    @property
    def values_redacted(self) -> int:
        """Matches found (dry run) or replaced (applied)."""
        return len(self.findings)

    @property
    def clean(self) -> bool:
        """Whether no row holds a leaked credential."""
        return not self.findings

    def render(self) -> str:
        """A human-readable report: every row and path, then the counts."""
        verb = "redacted" if self.applied else "would redact"
        lines = [f"{self.backend}: {'APPLY' if self.applied else 'DRY RUN'}"]
        lines.extend(f"  {verb} {finding.render()}" for finding in self.findings)
        lines.extend(f"  skipped unreadable payload_json {key}" for key in self.unreadable)
        per_table = Counter(f.table for f in self.findings)
        for table, scanned in self.rows_scanned.items():
            changed = len({f.row_key for f in self.findings if f.table == table})
            lines.append(
                f"  {table}: {scanned} rows scanned, {changed} rows {verb}, "
                f"{per_table[table]} values"
            )
        lines.append(
            f"  total: {self.rows_to_change} rows, {self.values_redacted} values {verb}"
            + ("" if self.applied or self.clean else " (re-run with --apply to write)")
        )
        lines.extend(self.caveat)
        return "\n".join(lines)

    #: Printed under every report. The scrub matches the ``CredentialRef``
    #: shape only; the same pre-PIR-878 bug wrote every opaque value's
    #: audit-excluded fields, PHI among them, which this tool cannot recognise.
    caveat: ClassVar[tuple[str, ...]] = (
        "  NOTE: this finds leaked CredentialRef secrets only. Before PIR-878 every opaque",
        "  value's hidden fields were written too (e.g. pirn-health ClinicalRecord.patient_id).",
        "  A clean result does NOT mean this history holds no PHI or other private fields.",
        "  See docs/guides/credential-history-scrub.md (type-aware scrub: PIR-889).",
    )
