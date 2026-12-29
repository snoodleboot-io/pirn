"""The lineage "value not stored" marker in every ``RunHistory`` backend (PIR-885).

A run with a ``RECOMPUTE`` knot is recorded to each backend; the marker must
come back on the loaded row, and on the SQL backends it must also land in the
lineage table's own ``value_stored`` column.  Postgres is covered by the mocked
pool in ``tests/integration/test_postgres_mock.py`` and against a live server in
``tests/integration/test_postgres_real.py`` (``needs_postgres``).
"""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from typing import Any

import pytest

from pirn.backends.base.run_history import RunHistory
from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.tapestry import Tapestry


class Triple(Knot):
    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> int:
        return x * 3


def _duckdb() -> RunHistory:
    pytest.importorskip("duckdb")
    from pirn.backends.duckdb_history import DuckDBHistory

    return DuckDBHistory(path=":memory:")


_backends: dict[str, Callable[[], RunHistory]] = {
    "in_memory": InMemoryHistory,
    "sqlite": lambda: SQLiteHistory(path=":memory:"),
    "duckdb": _duckdb,
}


async def _record(history: RunHistory) -> RunResult:
    with Tapestry(history=history) as tapestry:
        x = Parameter(name="x", type_=int)
        Triple(
            x=x,
            _config=KnotConfig(id="recomputed", value_retention=ValueRetentionMode.RECOMPUTE),
        )
        Triple(x=x, _config=KnotConfig(id="stored"))
    return await tapestry.run(RunRequest(parameters={"x": 2}))


@pytest.mark.parametrize("backend", sorted(_backends))
async def test_the_marker_round_trips_through_the_backend(backend: str) -> None:
    # Arrange
    history = _backends[backend]()
    result = await _record(history)

    # Act
    loaded = await history.get_run(result.run_id)
    by_knot = await history.query_lineage_by_knot_id("recomputed")

    # Assert
    assert loaded is not None
    rows = {row.knot_id: row for row in loaded.lineage}
    assert rows["recomputed"].value_stored is False
    assert rows["recomputed"].output_hash is not None
    assert rows["stored"].value_stored is True
    assert [row.value_stored for row in by_knot] == [False]


async def test_sqlite_writes_the_marker_to_its_column() -> None:
    # Arrange
    history = SQLiteHistory(path=":memory:")
    result = await _record(history)

    # Act
    column = dict(
        history._conn.execute(
            "SELECT knot_id, value_stored FROM lineage WHERE run_id = ?", (result.run_id,)
        ).fetchall()
    )

    # Assert
    assert column["recomputed"] == 0
    assert column["stored"] == 1


async def test_duckdb_writes_the_marker_to_its_column() -> None:
    # Arrange
    duckdb = pytest.importorskip("duckdb")
    from pirn.backends.duckdb_history import DuckDBHistory

    conn = duckdb.connect(":memory:")
    history = DuckDBHistory(connection=conn)
    result = await _record(history)

    # Act
    column = dict(
        conn.execute(
            "SELECT knot_id, value_stored FROM lineage WHERE run_id = ?", (result.run_id,)
        ).fetchall()
    )

    # Assert
    assert column["recomputed"] is False
    assert column["stored"] is True


async def test_sqlite_adds_the_column_to_a_version_4_database(tmp_path: Any) -> None:
    # Arrange — a database written by the previous schema version.
    path = str(tmp_path / "v4.db")
    old = SQLiteHistory(path=path)
    old._ensure_init()
    old._conn.execute("ALTER TABLE lineage DROP COLUMN value_stored")
    old._conn.execute("ALTER TABLE lineage DROP COLUMN seq")
    old._conn.execute("UPDATE pirn_schema_version SET version = 4 WHERE component = 'history'")
    old._conn.commit()
    old._conn.close()

    # Act
    history = SQLiteHistory(path=path)
    result = await _record(history)

    # Assert
    loaded = await history.get_run(result.run_id)
    assert loaded is not None
    assert {row.knot_id: row.value_stored for row in loaded.lineage}["recomputed"] is False
    with sqlite3.connect(path) as conn:
        version = conn.execute(
            "SELECT version FROM pirn_schema_version WHERE component = 'history'"
        ).fetchone()
    assert version == (6,)


async def test_a_run_recorded_before_schema_6_reads_back_its_inline_lineage(
    tmp_path: Any,
) -> None:
    # Arrange — a version-5 row: the run JSON carries its lineage, rows have no seq.
    path = str(tmp_path / "v5.db")
    history = SQLiteHistory(path=path)
    result = await _record(history)
    from pirn.backends.base.run_record_json import RunRecordJson

    history._conn.execute(
        "UPDATE runs SET payload_json = ? WHERE run_id = ?",
        (RunRecordJson.dumps(result), result.run_id),
    )
    history._conn.execute("UPDATE lineage SET seq = NULL")
    history._conn.commit()

    # Act
    loaded = await history.get_run(result.run_id)

    # Assert
    assert loaded is not None
    assert [row.knot_id for row in loaded.lineage] == [row.knot_id for row in result.lineage]
