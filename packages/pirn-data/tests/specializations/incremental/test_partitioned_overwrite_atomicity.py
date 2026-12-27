"""``PartitionedOverwrite`` replaces a partition atomically."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.incremental.partitioned_overwrite import PartitionedOverwrite


class _CountingPool(SqlitePool):
    def __init__(self) -> None:
        super().__init__(SqliteConfig(database=":memory:"))
        self.executes = 0

    async def execute(self, query: str, parameters: Iterable[Any] | None = None) -> Any:
        self.executes += 1
        return await super().execute(query, parameters)


class TestPartitionedOverwriteAtomicity(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        await self.src.execute("CREATE TABLE s (d TEXT, v INTEGER)")
        self.tgt = _CountingPool()
        await self.tgt.execute("CREATE TABLE t (d TEXT, v INTEGER CHECK (v >= 0))")
        await self.tgt.execute_many(
            "INSERT INTO t VALUES (?, ?)", [("p1", 1), ("p1", 2), ("p2", 9)]
        )
        self.tgt.executes = 0

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _overwrite(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        await self.src.execute("DELETE FROM s")
        await self.src.execute_many("INSERT INTO s VALUES (?, ?)", rows)
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT d, v FROM s ORDER BY rowid",
            "target_pool": self.tgt,
            "target_table": "t",
            "partition_column": "d",
            "partition_value": "p1",
            "source_columns": ("d", "v"),
        }
        knot = PartitionedOverwrite(**arguments, _config=KnotConfig(id="po"))
        return await knot.process(**arguments)

    async def test_failure_mid_insert_leaves_the_old_partition_intact(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self._overwrite([("p1", 10), ("p1", 20), ("p1", -1), ("p1", 30)])
        rows = await self.tgt.fetch_all("SELECT d, v FROM t ORDER BY d, v")
        self.assertEqual(rows, [("p1", 1), ("p1", 2), ("p2", 9)])

    async def test_success_replaces_only_the_partition(self) -> None:
        result = await self._overwrite([("p1", 10), ("p1", 20)])
        self.assertEqual(result["rows_inserted"], 2)
        rows = await self.tgt.fetch_all("SELECT d, v FROM t ORDER BY d, v")
        self.assertEqual(rows, [("p1", 10), ("p1", 20), ("p2", 9)])

    async def test_empty_source_still_clears_the_partition(self) -> None:
        result = await self._overwrite([])
        self.assertEqual(result["rows_inserted"], 0)
        self.assertEqual(await self.tgt.fetch_all("SELECT d, v FROM t"), [("p2", 9)])

    async def test_inserts_do_not_cost_a_statement_per_row(self) -> None:
        await self._overwrite([("p1", i) for i in range(500)])
        self.assertEqual(self.tgt.executes, 0)
