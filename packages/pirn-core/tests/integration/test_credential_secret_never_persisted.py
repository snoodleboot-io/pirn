"""Whole-system check: no backend or exporter writes a ``CredentialRef``'s secret.

PIR-888. ``CredentialLeakScenario`` runs real pipelines that carry one
credential, with a unique sentinel secret, through every placement that used
to leak, into a history, a tapestry store and every emitter at once. Each test
then greps every byte that came out — database files and query dumps, the
read-back records, emitted messages, every captured log record, the explorer
HTML — for the sentinel. Postgres runs the same scenario in
``tests/integration/test_postgres_real.py``.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.backends.sqlite.sqlite_store import SQLiteStore
from pirn.core.knot_config import KnotConfig
from pirn.security.credential_ref import CredentialRef
from pirn.viz.explorer_html_generator import ExplorerHtmlGenerator
from tests.integration.credential_leak_scenario import Capture, CredentialLeakScenario


def captured_logs(caplog: pytest.LogCaptureFixture) -> str:
    """Every record any logger produced during the test, message and extras."""
    lines: list[str] = []
    for record in caplog.records:
        extras = {k: v for k, v in record.__dict__.items() if k.startswith("pirn_")}
        lines.append(f"{record.name} {record.getMessage()} {json.dumps(extras, default=repr)}")
        if record.exc_text:
            lines.append(record.exc_text)
    return "\n".join(lines)


def files_under(folder: Path) -> bytes:
    """Every byte of every file under ``folder`` (databases, WAL/SHM, journals)."""
    return b"".join(p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file())


async def test_in_memory_round_trip_history_and_every_emitter(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    history = InMemoryHistory(round_trip=True)
    capture = Capture()

    live = await CredentialLeakScenario.run(history, capture=capture)

    read_back = await CredentialLeakScenario.read_back(history, live.run_id)
    CredentialLeakScenario.assert_absent("in-memory round-trip history", read_back)
    assert "pirn.security.credential_ref.CredentialRef" in read_back
    for marker in ("POST https://hooks.example/result", "KAFKA pirn", "VALKEY pirn:result"):
        assert marker in capture.text(), marker
    assert "SPAN run:" in capture.text()
    assert "SPAN tool:announce" in capture.text()
    CredentialLeakScenario.assert_absent("emitters", capture.text())
    CredentialLeakScenario.assert_absent("captured logs", captured_logs(caplog))


async def test_sqlite_history_and_store_files_and_the_explorer(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    db_dir = tmp_path / "pipelines"
    db_dir.mkdir()
    history = SQLiteHistory(path=str(db_dir / "history.db"))
    store = SQLiteStore(path=str(db_dir / "store.db"))
    capture = Capture()

    live = await CredentialLeakScenario.run(history, store, capture)

    read_back = await CredentialLeakScenario.read_back(history, live.run_id)
    CredentialLeakScenario.assert_absent("SQLite read-back", read_back)
    for name in ("history.db", "store.db"):
        with closing(sqlite3.connect(db_dir / name)) as conn:
            CredentialLeakScenario.assert_absent(f"{name} dump", "\n".join(conn.iterdump()))
    CredentialLeakScenario.assert_absent("SQLite files on disk", files_under(db_dir))
    html = ExplorerHtmlGenerator.generate(db_dir)
    assert live.run_id in html
    CredentialLeakScenario.assert_absent("explorer HTML", html)
    CredentialLeakScenario.assert_absent("emitters", capture.text())
    CredentialLeakScenario.assert_absent("captured logs", captured_logs(caplog))


async def test_duckdb_history_file(tmp_path: Path) -> None:
    duckdb = pytest.importorskip("duckdb")
    from pirn.backends.duckdb_history import DuckDBHistory

    path = tmp_path / "history.duckdb"
    history = DuckDBHistory(path=str(path))

    live = await CredentialLeakScenario.run(history)

    read_back = await CredentialLeakScenario.read_back(history, live.run_id)
    CredentialLeakScenario.assert_absent("DuckDB read-back", read_back)
    history._conn.execute("CHECKPOINT")
    history._conn.close()
    conn = duckdb.connect(str(path))
    try:
        tables = [row[0] for row in conn.execute("SHOW TABLES").fetchall()]
        dump = "\n".join(
            repr(conn.execute(f"SELECT * FROM {table}").fetchall()) for table in tables
        )
    finally:
        conn.close()
    CredentialLeakScenario.assert_absent("DuckDB table dump", dump)
    CredentialLeakScenario.assert_absent("DuckDB file on disk", files_under(tmp_path))


def test_a_knot_config_has_no_field_a_credential_could_sit_in() -> None:
    """``TapestryStore`` backends persist ``knot.config.model_dump_json()``.

    ``KnotConfig`` forbids extra fields and its only open field
    (``transport: Any``) is excluded from serialisation, so a credential can
    never reach a store through it; a knot's literal config values (where a
    ``CredentialRef`` does go) are hashed into lineage, never stored.
    """
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        KnotConfig.model_validate({"id": "k", "token": CredentialRef("x")})
    config = KnotConfig(id="k", transport=CredentialRef(CredentialLeakScenario.secret))
    CredentialLeakScenario.assert_absent("KnotConfig JSON", config.model_dump_json())
    open_fields = {
        name
        for name, field in KnotConfig.model_fields.items()
        if not field.exclude and "Any" in str(field.annotation)
    }
    assert open_fields == set()
