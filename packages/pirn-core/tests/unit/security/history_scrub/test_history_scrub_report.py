"""HistoryScrubReport counts and rendering."""

from __future__ import annotations

from pirn.security.history_scrub.history_scrub_finding import HistoryScrubFinding
from pirn.security.history_scrub.history_scrub_report import HistoryScrubReport


def make(*, applied: bool) -> HistoryScrubReport:
    return HistoryScrubReport(
        backend="sqlite",
        applied=applied,
        rows_scanned={"runs": 5, "lineage": 9},
        findings=(
            HistoryScrubFinding("runs", ("r1",), "$.outputs.a"),
            HistoryScrubFinding("runs", ("r1",), "$.outputs.b"),
            HistoryScrubFinding("lineage", ("r1", "k"), "$.extra.cred"),
        ),
    )


def body(report: HistoryScrubReport) -> list[str]:
    """The rendered lines above the standing caveat."""
    lines = report.render().splitlines()
    assert lines[-len(HistoryScrubReport.caveat) :] == list(HistoryScrubReport.caveat)
    return lines[: -len(HistoryScrubReport.caveat)]


def test_counts_rows_and_values() -> None:
    report = make(applied=False)

    assert report.rows_to_change == 2
    assert report.values_redacted == 3
    assert not report.clean


def test_dry_run_render_names_every_path_and_the_totals() -> None:
    assert body(make(applied=False)) == [
        "sqlite: DRY RUN",
        "  would redact runs[r1] $.outputs.a",
        "  would redact runs[r1] $.outputs.b",
        "  would redact lineage[r1, k] $.extra.cred",
        "  runs: 5 rows scanned, 1 rows would redact, 2 values",
        "  lineage: 9 rows scanned, 1 rows would redact, 1 values",
        "  total: 2 rows, 3 values would redact (re-run with --apply to write)",
    ]


def test_applied_render_says_redacted() -> None:
    lines = body(make(applied=True))

    assert lines[0] == "sqlite: APPLY"
    assert lines[-1] == "  total: 2 rows, 3 values redacted"


def test_an_empty_report_is_clean_but_still_warns_about_other_fields() -> None:
    report = HistoryScrubReport(backend="postgres", applied=False)

    assert report.clean
    assert body(report)[-1] == "  total: 0 rows, 0 values would redact"
    caveat = "\n".join(HistoryScrubReport.caveat)
    assert "does NOT mean this history holds no PHI" in caveat
    assert "PIR-889" in caveat
