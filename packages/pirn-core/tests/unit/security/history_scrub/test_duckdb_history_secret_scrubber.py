"""DuckDBHistorySecretScrubber against a database written the pre-PIR-878 way."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest

duckdb = pytest.importorskip("duckdb")

from pirn.backends.duckdb_history import DuckDBHistory
from pirn.security.history_scrub.duckdb_history_secret_scrubber import (
    DuckDBHistorySecretScrubber,
)
from pirn.security.history_scrub.history_scrub_error import HistoryScrubError
from tests.unit.security.history_scrub.legacy_history_rows import LegacyHistoryRows

SECRET = LegacyHistoryRows.secret


def file_bytes(path: Path) -> bytes:
    return b"".join(p.read_bytes() for p in sorted(path.parent.glob(f"{path.name}*")))


def dump(path: Path, table: str) -> list[tuple[object, ...]]:
    conn = duckdb.connect(str(path))
    try:
        return conn.execute(f"SELECT * FROM {table} ORDER BY ALL").fetchall()
    finally:
        conn.close()


@pytest.fixture
async def legacy_db(tmp_path: Path) -> Path:
    path = tmp_path / "history.duckdb"
    await LegacyHistoryRows.build_duckdb(path)
    assert SECRET.encode() in file_bytes(path)
    return path


async def test_dry_run_reports_and_writes_nothing(legacy_db: Path) -> None:
    before = dump(legacy_db, "runs")

    report = await DuckDBHistorySecretScrubber(path=legacy_db).run()

    assert not report.applied
    assert report.rows_scanned == {"runs": 3, "lineage": 2}
    rendered = [f.render() for f in report.findings]
    for path in LegacyHistoryRows.run_paths:
        assert f"runs[run-a] {path}" in rendered
    assert "lineage[run-b, fetch] $.extra.cred" in rendered
    assert report.rows_to_change == 4
    assert dump(legacy_db, "runs") == before


async def test_apply_removes_the_secret_from_every_byte_of_the_file(legacy_db: Path) -> None:
    os.chmod(legacy_db, 0o600)

    report = await DuckDBHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert report.values_redacted == 2 * (len(LegacyHistoryRows.run_paths) + 1)
    # An UPDATE + CHECKPOINT alone leaves the old blocks in the file; the
    # scrubber rewrites it into a fresh one.
    assert SECRET.encode() not in file_bytes(legacy_db)
    assert stat.S_IMODE(legacy_db.stat().st_mode) == 0o600
    assert sorted(p.name for p in legacy_db.parent.iterdir()) == ["history.duckdb"]


async def test_apply_keeps_other_values_and_the_schema(legacy_db: Path) -> None:
    clean_before = [row for row in dump(legacy_db, "runs") if row[0] == "run-clean"]

    await DuckDBHistorySecretScrubber(path=legacy_db).run(apply=True)

    rows = {row[0]: row for row in dump(legacy_db, "runs")}
    assert [rows["run-clean"]] == clean_before
    conn = duckdb.connect(str(legacy_db))
    payload = conn.execute("SELECT payload_json FROM runs WHERE run_id = 'run-a'").fetchone()
    conn.close()
    assert payload is not None
    LegacyHistoryRows.assert_scrubbed_run(json.loads(str(payload[0])))
    history = DuckDBHistory(path=str(legacy_db))
    back = await history.get_run("run-b")
    assert back is not None
    assert back.outputs["direct"] == LegacyHistoryRows.redacted
    # Primary keys survive the rewrite: a duplicate insert is still refused.
    with pytest.raises(duckdb.ConstraintException):
        history._conn.execute(
            "INSERT INTO runs (run_id, succeeded, started_at, finished_at, dispatcher, "
            "payload_json) VALUES ('run-a', true, now(), now(), 'd', '{}')"
        )
    history._conn.close()


async def test_second_apply_is_a_no_op(legacy_db: Path) -> None:
    await DuckDBHistorySecretScrubber(path=legacy_db).run(apply=True)
    once = dump(legacy_db, "runs")

    again = await DuckDBHistorySecretScrubber(path=legacy_db).run(apply=True)

    assert again.clean
    assert dump(legacy_db, "runs") == once


async def test_refuses_a_database_that_is_not_a_history(tmp_path: Path) -> None:
    path = tmp_path / "other.duckdb"
    conn = duckdb.connect(str(path))
    conn.execute("CREATE TABLE lineage (run_id VARCHAR, knot_id VARCHAR, payload_json VARCHAR)")
    conn.close()

    with pytest.raises(HistoryScrubError, match="no table runs"):
        await DuckDBHistorySecretScrubber(path=path).run(apply=True)


async def test_never_creates_a_database_at_a_missing_path(tmp_path: Path) -> None:
    path = tmp_path / "typo.duckdb"

    with pytest.raises(HistoryScrubError, match="no DuckDB database"):
        await DuckDBHistorySecretScrubber(path=path).run()

    assert not path.exists()
