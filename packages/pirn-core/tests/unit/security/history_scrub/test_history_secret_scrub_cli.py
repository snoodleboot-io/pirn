"""The ``pirn-scrub-history`` console script (PIR-888)."""

from __future__ import annotations

import asyncio
import sqlite3
import subprocess
import sys
from contextlib import closing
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


# Driver errors exit 2, never 1: a detection script reads 1 as "leaks found".


def test_a_file_that_is_not_sqlite_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "garbage.db"
    path.write_bytes(b"this is not a database file" * 200)

    code = HistorySecretScrubCli.main(["sqlite", str(path)])

    assert code == 2
    assert "DatabaseError" in capsys.readouterr().err


def test_a_sqlite_file_in_use_exits_2(
    legacy_sqlite: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    with closing(sqlite3.connect(legacy_sqlite, isolation_level=None)) as reader:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM runs").fetchone()

        code = HistorySecretScrubCli.main(["sqlite", str(legacy_sqlite), "--apply"])

        reader.execute("COMMIT")
    assert code == 2
    assert "in use by another connection" in capsys.readouterr().err


def test_a_duckdb_file_locked_by_another_process_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("duckdb")
    path = tmp_path / "history.duckdb"
    asyncio.run(LegacyHistoryRows.build_duckdb(path))
    holder = subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import duckdb, sys, time; c = duckdb.connect(sys.argv[1]); "
            "print('ready', flush=True); time.sleep(60)",
            str(path),
        ],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert holder.stdout is not None
        assert holder.stdout.readline().strip() == "ready"

        code = HistorySecretScrubCli.main(["duckdb", str(path), "--apply"])
    finally:
        holder.kill()
        holder.wait()
    assert code == 2
    assert "IOException" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("dsn", "error"),
    [
        ("postgresql://scrubber:hunter2-PIR888@127.0.0.1:notaport/pirn", "ValueError"),
        (
            "postgresql://scrubber:hunter2-PIR888@127.0.0.1:5432/pirn?sslmode=bogus",
            "ClientConfigurationError",
        ),
        ("postgresql://scrubber:hunter2-PIR888@127.0.0.1:1/pirn", "ConnectionRefusedError"),
    ],
)
def test_postgres_driver_errors_exit_2_without_the_dsn_or_password(
    dsn: str, error: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    pytest.importorskip("asyncpg")
    monkeypatch.setenv(HistorySecretScrubCli.dsn_env, dsn)

    code = HistorySecretScrubCli.main(["postgres", "-"])

    err = capsys.readouterr().err
    assert code == 2
    assert error in err
    assert "hunter2-PIR888" not in err
    assert dsn not in err


def test_safe_message_strips_the_dsn_and_any_password() -> None:
    dsn = "postgresql://scrubber:hunter2-PIR888@db.internal:5432/pirn"
    raw = ValueError(f"cannot connect to {dsn}; also password=hunter2-PIR888 and ://a:b@host")

    message = HistorySecretScrubCli._safe_message(raw, dsn)

    assert "hunter2-PIR888" not in message
    assert dsn not in message
    assert "a:b@" not in message


def test_driver_errors_are_expected_once_the_driver_is_loaded() -> None:
    asyncpg = pytest.importorskip("asyncpg")
    duckdb = pytest.importorskip("duckdb")

    expected = HistorySecretScrubCli._expected_errors()

    for error in (asyncpg.PostgresError, asyncpg.InterfaceError, duckdb.IOException):
        assert issubclass(error, expected)
    assert issubclass(sqlite3.OperationalError, expected)
    assert not issubclass(KeyError, expected)
