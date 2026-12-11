"""SQLiteHistorySecretScrubber against a database written the pre-PIR-878 way."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.run_result import RunResult
from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from pirn.security.history_scrub.sqlite_history_secret_scrubber import (
    SQLiteHistorySecretScrubber,
)
from pirn.viz.explorer_html_generator import ExplorerHtmlGenerator
from tests.unit.security.history_scrub.legacy_history_rows import LegacyHistoryRows

SECRET = LegacyHistoryRows.secret


def file_bytes(path: Path) -> bytes:
    """The database file and any WAL/SHM/journal beside it."""
    return b"".join(p.read_bytes() for p in sorted(path.parent.glob(f"{path.name}*")))


def table_dump(path: Path, table: str) -> list[tuple[object, ...]]:
    with closing(sqlite3.connect(path)) as conn:
        return conn.execute(f"SELECT * FROM {table} ORDER BY run_id").fetchall()


def columns(path: Path, table: str) -> list[str]:
    with closing(sqlite3.connect(path)) as conn:
        return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


@pytest.fixture
async def legacy_db(tmp_path: Path) -> Path:
    path = tmp_path / "history.db"
    await LegacyHistoryRows.build_sqlite(path)
    assert SECRET.encode() in file_bytes(path)
    return path


async def test_dry_run_reports_every_row_and_path_and_writes_nothing(legacy_db: Path) -> None:
    before = file_bytes(legacy_db)

    report = await SQLiteHistorySecretScrubber(path=legacy_db).run()

    assert not report.applied
    assert report.rows_scanned == {"runs": 3, "lineage": 2}
    rendered = [f.render() for f in report.findings]
    for run_id in ("run-a", "run-b"):
        for path in LegacyHistoryRows.run_paths:
            assert f"runs[{run_id}] {path}" in rendered
        assert f"lineage[{run_id}, fetch] $.extra.cred" in rendered
    assert report.values_redacted == 2 * (len(LegacyHistoryRows.run_paths) + 1)
    assert report.rows_to_change == 4
    assert SECRET not in report.render()
    assert "would redact" in report.render()
    assert file_bytes(legacy_db) == before


async def test_apply_removes_the_secret_from_every_byte_of_the_file(legacy_db: Path) -> None:
    report = await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert report.applied
    assert report.values_redacted == 2 * (len(LegacyHistoryRows.run_paths) + 1)
    assert SECRET.encode() not in file_bytes(legacy_db)


async def test_apply_leaves_every_other_value_unchanged(legacy_db: Path) -> None:
    runs_before = {row[0]: row for row in table_dump(legacy_db, "runs")}
    lineage_before = table_dump(legacy_db, "lineage")
    payload = columns(legacy_db, "runs").index("payload_json")
    lineage_payload = columns(legacy_db, "lineage").index("payload_json")

    await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    runs_after = {row[0]: row for row in table_dump(legacy_db, "runs")}
    # The clean run's row is untouched, byte for byte.
    assert runs_after["run-clean"] == runs_before["run-clean"]
    for run_id in ("run-a", "run-b"):
        before, after = runs_before[run_id], runs_after[run_id]
        assert [v for i, v in enumerate(after) if i != payload] == [
            v for i, v in enumerate(before) if i != payload
        ]
        document = json.loads(str(after[payload]))
        LegacyHistoryRows.assert_scrubbed_run(document)
    for before, after in zip(lineage_before, table_dump(legacy_db, "lineage"), strict=True):
        assert after[:lineage_payload] == before[:lineage_payload]
        assert json.loads(str(after[lineage_payload]))["extra"] == {
            "cred": LegacyHistoryRows.redacted,
            "attempts": 2,
        }


async def test_scrubbed_rows_still_read_back_through_the_history(legacy_db: Path) -> None:
    await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)
    history = SQLiteHistory(path=str(legacy_db))

    back = await history.get_run("run-a")
    rows = await history.query_lineage_by_knot_id("fetch")

    assert isinstance(back, RunResult)
    assert back.outputs["direct"] == LegacyHistoryRows.redacted
    assert [row.extra["cred"] for row in rows] == [LegacyHistoryRows.redacted] * 2
    history._conn.close()


async def test_second_apply_finds_nothing_and_writes_nothing(legacy_db: Path) -> None:
    await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)
    once = file_bytes(legacy_db)

    again = await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert again.clean
    assert file_bytes(legacy_db) == once


async def test_a_failed_update_rolls_the_whole_scrub_back(legacy_db: Path) -> None:
    with closing(sqlite3.connect(legacy_db)) as conn:
        conn.execute(
            "CREATE TRIGGER refuse BEFORE UPDATE ON lineage "
            "BEGIN SELECT RAISE(ABORT, 'refused'); END"
        )
        conn.commit()
    runs_before = table_dump(legacy_db, "runs")

    with pytest.raises(sqlite3.IntegrityError, match="refused"):
        await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    # The runs table was rewritten first; the lineage failure undid it.
    assert table_dump(legacy_db, "runs") == runs_before


async def test_an_unreadable_row_is_reported_and_left_alone(legacy_db: Path) -> None:
    with closing(sqlite3.connect(legacy_db)) as conn:
        conn.execute(
            "INSERT INTO runs (run_id, succeeded, started_at, finished_at, dispatcher, "
            "payload_json) VALUES ('run-broken', 1, 'x', 'x', 'd', '{not json')"
        )
        conn.commit()

    report = await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert report.unreadable == ("runs[run-broken]",)
    assert "skipped unreadable payload_json runs[run-broken]" in report.render()
    with closing(sqlite3.connect(legacy_db)) as conn:
        row = conn.execute("SELECT payload_json FROM runs WHERE run_id = 'run-broken'").fetchone()
    assert row == ("{not json",)


async def test_explorer_html_carries_the_secret_until_the_history_is_scrubbed(
    legacy_db: Path,
) -> None:
    # The explorer re-renders what the history holds, lineage extra included.
    assert SECRET in ExplorerHtmlGenerator.generate(legacy_db.parent)

    await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert SECRET not in ExplorerHtmlGenerator.generate(legacy_db.parent)


async def test_refuses_a_database_that_is_not_a_history(tmp_path: Path) -> None:
    path = tmp_path / "other.db"
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("CREATE TABLE runs (run_id TEXT, payload_json TEXT)")
        conn.commit()

    with pytest.raises(HistoryScrubError, match="no table lineage") as raised:
        await SQLiteHistorySecretScrubber(path=path).run(apply=True)

    assert raised.value.backend == "sqlite"


async def test_never_creates_a_database_at_a_missing_path(tmp_path: Path) -> None:
    path = tmp_path / "typo.db"

    with pytest.raises(HistoryScrubError, match="no SQLite database"):
        await SQLiteHistorySecretScrubber(path=path).run()

    assert not path.exists()


async def test_apply_refuses_while_a_reader_holds_a_snapshot(legacy_db: Path) -> None:
    """Without the exclusive lock, VACUUM went to the WAL, the checkpoint came
    back busy, and the main file kept every secret while the tool reported success."""
    with closing(sqlite3.connect(legacy_db, isolation_level=None)) as reader:
        reader.execute("PRAGMA journal_mode=WAL")
        reader.execute("BEGIN")
        reader.execute("SELECT count(*) FROM runs").fetchone()
        runs_before = table_dump(legacy_db, "runs")

        with pytest.raises(HistoryScrubError, match="in use by another connection"):
            await SQLiteHistorySecretScrubber(path=legacy_db, busy_timeout=0.1).run(apply=True)

        assert table_dump(legacy_db, "runs") == runs_before
        reader.execute("COMMIT")

    report = await SQLiteHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert not report.clean
    assert SECRET.encode() not in file_bytes(legacy_db)


async def test_apply_keeps_other_connections_out_until_it_is_done(legacy_db: Path) -> None:
    scrubber = SQLiteHistorySecretScrubber(path=legacy_db, busy_timeout=0.1)
    uri = f"{legacy_db.resolve().as_uri()}?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, isolation_level=None, timeout=0.1)) as conn:
        scrubber._lock_exclusively(conn)
        with (
            closing(sqlite3.connect(legacy_db, timeout=0.1)) as other,
            pytest.raises(sqlite3.OperationalError, match="locked"),
        ):
            other.execute("SELECT count(*) FROM runs").fetchone()


class FakeCheckpoint:
    """A connection whose ``wal_checkpoint`` returns a fixed row."""

    def __init__(self, row: tuple[int, int, int]) -> None:
        self.row = row
        self.statements: list[str] = []

    def execute(self, statement: str) -> FakeCheckpoint:
        self.statements.append(statement)
        return self

    def fetchone(self) -> tuple[int, int, int]:
        return self.row


@pytest.mark.parametrize("row", [(1, 3, 0), (0, 5, 3)])
def test_an_incomplete_wal_checkpoint_is_an_error_not_a_success(
    tmp_path: Path, row: tuple[int, int, int]
) -> None:
    scrubber = SQLiteHistorySecretScrubber(path=tmp_path / "h.db")

    with pytest.raises(HistoryScrubError, match="did not complete"):
        scrubber._purge_old_bytes(FakeCheckpoint(row))


@pytest.mark.parametrize("row", [(0, 0, 0), (0, -1, -1)])
def test_a_complete_or_non_wal_checkpoint_passes(tmp_path: Path, row: tuple[int, int, int]) -> None:
    fake = FakeCheckpoint(row)

    SQLiteHistorySecretScrubber(path=tmp_path / "h.db")._purge_old_bytes(fake)

    assert fake.statements == ["VACUUM", "PRAGMA wal_checkpoint(TRUNCATE)"]


async def test_dry_run_reads_while_another_connection_is_writing(legacy_db: Path) -> None:
    with closing(sqlite3.connect(legacy_db, isolation_level=None)) as writer:
        writer.execute("PRAGMA journal_mode=WAL")
        writer.execute("BEGIN IMMEDIATE")

        report = await SQLiteHistorySecretScrubber(path=legacy_db, busy_timeout=0.1).run()

        writer.execute("ROLLBACK")
    assert report.values_redacted == 2 * (len(LegacyHistoryRows.run_paths) + 1)
