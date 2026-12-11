"""The ``pirn-scrub-history`` console script (PIR-888)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from pirn.security.history_scrub.history_secret_scrub_cli import HistorySecretScrubCli
from tests.unit.security.history_scrub.legacy_history_rows import LegacyHistoryRows


@pytest.fixture
def legacy_sqlite(tmp_path: Path) -> Path:
    path = tmp_path / "history.db"
    asyncio.run(LegacyHistoryRows.build_sqlite(path))
    return path


def test_dry_run_exits_1_and_lists_what_it_would_redact(
    legacy_sqlite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code = HistorySecretScrubCli.main(["sqlite", str(legacy_sqlite)])

    out = capsys.readouterr().out
    assert code == 1
    assert out.startswith("sqlite: DRY RUN")
    assert "would redact runs[run-a] $.outputs.direct" in out
    assert "re-run with --apply" in out
    assert LegacyHistoryRows.secret not in out
    assert LegacyHistoryRows.secret.encode() in legacy_sqlite.read_bytes()


def test_apply_exits_0_and_a_later_dry_run_is_clean(
    legacy_sqlite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    applied = HistorySecretScrubCli.main(["sqlite", str(legacy_sqlite), "--apply"])
    first = capsys.readouterr().out
    checked = HistorySecretScrubCli.main(["sqlite", str(legacy_sqlite)])
    second = capsys.readouterr().out

    assert applied == 0
    assert first.startswith("sqlite: APPLY")
    assert "total: 4 rows, 14 values redacted" in first
    assert checked == 0
    assert "total: 0 rows, 0 values would redact" in second
    assert LegacyHistoryRows.secret.encode() not in legacy_sqlite.read_bytes()


def test_duckdb_backend(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    pytest.importorskip("duckdb")
    path = tmp_path / "history.duckdb"
    asyncio.run(LegacyHistoryRows.build_duckdb(path))

    assert HistorySecretScrubCli.main(["duckdb", str(path)]) == 1
    assert HistorySecretScrubCli.main(["duckdb", str(path), "--apply"]) == 0
    assert HistorySecretScrubCli.main(["duckdb", str(path)]) == 0
    assert "duckdb: DRY RUN" in capsys.readouterr().out


def test_a_missing_database_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = HistorySecretScrubCli.main(["sqlite", str(tmp_path / "missing.db")])

    assert code == 2
    assert "no SQLite database" in capsys.readouterr().err


def test_postgres_dash_reads_the_dsn_from_the_environment(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv(HistorySecretScrubCli.dsn_env, raising=False)

    code = HistorySecretScrubCli.main(["postgres", "-"])

    assert code == 2
    assert f"${HistorySecretScrubCli.dsn_env} is not set" in capsys.readouterr().err


def test_an_unknown_backend_is_a_usage_error() -> None:
    with pytest.raises(SystemExit) as raised:
        HistorySecretScrubCli.main(["mysql", "x"])

    assert raised.value.code == 2
