"""``FactTableLoad`` reads each dimension once and inserts the batch atomically."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.dimensional.fact_table_load import FactTableLoad


class _CountingPool(SqlitePool):
    def __init__(self) -> None:
        super().__init__(SqliteConfig(database=":memory:"))
        self.fetches = 0
        self.executes = 0

    async def fetch_all(self, query: str, parameters: Iterable[Any] | None = None) -> list[Any]:
        self.fetches += 1
        return await super().fetch_all(query, parameters)

    async def execute(self, query: str, parameters: Iterable[Any] | None = None) -> Any:
        self.executes += 1
        return await super().execute(query, parameters)


class TestFactTableLoadBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        await self.src.execute("CREATE TABLE s (order_id INTEGER, cust TEXT, amount INTEGER)")
        self.tgt = _CountingPool()
        await self.tgt.execute("CREATE TABLE dim_c (sk INTEGER, cust TEXT, is_current INTEGER)")
        await self.tgt.execute(
            "CREATE TABLE fact (order_id INTEGER, amount INTEGER CHECK (amount >= 0), c_sk INTEGER)"
        )
        await self.tgt.execute_many(
            "INSERT INTO dim_c VALUES (?, ?, ?)",
            [(1, "alice", 0), (2, "alice", 1), (3, "bob", 1)],
        )

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _load(self, source_rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        await self.src.execute("DELETE FROM s")
        await self.src.execute_many("INSERT INTO s VALUES (?, ?, ?)", source_rows)
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT order_id, cust, amount FROM s ORDER BY order_id",
            "target_pool": self.tgt,
            "target_table": "fact",
            "source_columns": ("order_id", "cust", "amount"),
            "fact_columns": ("order_id", "amount"),
            "dim_lookups": [
                {
                    "dim_table": "dim_c",
                    "natural_key_columns": ("cust",),
                    "surrogate_key_column": "sk",
                    "fact_fk_column": "c_sk",
                    "is_current_column": "is_current",
                }
            ],
            "unknown_sk": -1,
        }
        knot = FactTableLoad(**arguments, _config=KnotConfig(id="fact"))
        return await knot.process(**arguments)

    async def test_resolves_current_dimension_rows_and_counts_late_arrivals(self) -> None:
        result = await self._load([(1, "alice", 10), (2, "bob", 20), (3, "zed", 30), (4, None, 5)])
        self.assertEqual(result["rows_inserted"], 4)
        self.assertEqual(result["late_arriving_count"], 2)
        rows = await self.tgt.fetch_all("SELECT order_id, amount, c_sk FROM fact ORDER BY order_id")
        self.assertEqual(rows, [(1, 10, 2), (2, 20, 3), (3, 30, -1), (4, 5, -1)])

    async def test_statement_count_does_not_grow_with_the_batch(self) -> None:
        self.tgt.fetches = self.tgt.executes = 0
        await self._load([(i, "alice", 1) for i in range(1200)])
        # One distinct key: a single dimension read; the insert runs on the transaction.
        self.assertEqual(self.tgt.fetches, 1)
        self.assertEqual(self.tgt.executes, 0)
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM fact"), [(1200,)])

    async def test_many_distinct_keys_are_read_in_chunks(self) -> None:
        await self.tgt.execute_many(
            "INSERT INTO dim_c VALUES (?, ?, 1)", [(100 + i, f"c{i}") for i in range(1500)]
        )
        result = await self._load([(i, f"c{i}", 1) for i in range(1500)])
        self.assertEqual(result["late_arriving_count"], 0)
        rows = await self.tgt.fetch_all("SELECT c_sk FROM fact WHERE order_id = 1499")
        self.assertEqual(rows, [(1599,)])

    async def test_failed_insert_leaves_the_fact_table_empty(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self._load([(1, "alice", 10), (2, "bob", -5)])
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM fact"), [(0,)])
