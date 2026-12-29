"""Persisted runs keep output hashes and one copy of their lineage (PIR-904)."""

from __future__ import annotations

import json
from typing import Any

import pytest

from pirn.backends.base.run_history import RunHistory
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.exceptions.output_not_retained_error import OutputNotRetainedError
from pirn.tapestry import Tapestry


@KnotFactory.knot
async def _rows(n: int) -> list[dict[str, Any]]:
    return [{"id": i, "secret": f"value-{i}"} for i in range(n)]


@KnotFactory.knot
async def _count(rows: list[dict[str, Any]]) -> int:
    return len(rows)


def _histories() -> list[RunHistory]:
    histories: list[RunHistory] = [SQLiteHistory(path=":memory:")]
    try:
        from pirn.backends.duckdb_history import DuckDBHistory

        histories.append(DuckDBHistory())
    except ImportError:
        pass
    return histories


@pytest.mark.parametrize("history", _histories(), ids=lambda h: type(h).__name__)
async def test_persisted_run_has_hashes_lineage_once_and_reads_through_a_store(
    history: RunHistory,
) -> None:
    store = InMemoryDataStore()
    with Tapestry(history=history, data_store=store) as tapestry:
        rows = _rows(
            n=Parameter("n", int, _config=KnotConfig(id="n")), _config=KnotConfig(id="rows")
        )
        _count(rows=rows, _config=KnotConfig(id="count"))
    result = await tapestry.run(RunRequest(parameters={"n": 50}))

    payload = _run_payload(history, result.run_id)
    assert payload["lineage"] == []
    assert payload["outputs"] == {"__pirn_output_hashes__": result.outputs.output_hashes}
    assert "value-7" not in json.dumps(payload)

    back = await history.get_run(result.run_id)
    assert back is not None
    assert [row.knot_id for row in back.lineage] == [row.knot_id for row in result.lineage]
    assert back.outputs.output_hashes == result.outputs.output_hashes
    with pytest.raises(OutputNotRetainedError):
        back.outputs["count"]
    assert back.reading_values_from(store).outputs["count"] == 50


def _run_payload(history: RunHistory, run_id: str) -> dict[str, Any]:
    connection: Any = history._conn  # pyright: ignore[reportAttributeAccessIssue, reportUnknownMemberType]  # the raw row is what is pinned
    row = connection.execute("SELECT payload_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
    return json.loads(row[0])
