"""SCD merges read only the target rows whose key is in the batch."""

from __future__ import annotations

import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool

from pirn_data.specializations.key_filtered_fetch import KeyFilteredFetch
from pirn_data.specializations.scd.scd_type_1 import ScdType1
from pirn_data.specializations.scd.scd_type_2 import ScdType2
from pirn_data.specializations.scd.scd_type_7 import ScdType7


class _CountingPool(SqlitePool):
    """A SQLite pool that records how many rows each ``fetch_all`` returned."""

    def __init__(self) -> None:
        super().__init__(SqliteConfig(database=":memory:"))
        self.rows_returned: list[int] = []

    async def fetch_all(self, query: str, parameters: Iterable[Any] | None = None) -> list[Any]:
        rows = await super().fetch_all(query, parameters)
        self.rows_returned.append(len(rows))
        return rows


class TestKeyFilteredScdReads(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = _CountingPool()

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def _seed_type1(self, size: int) -> None:
        await self.pool.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, name TEXT)")
        await self.pool.execute_many(
            "INSERT INTO t (id, name) VALUES (?, ?)", [(i, f"n{i}") for i in range(size)]
        )
        self.pool.rows_returned.clear()

    async def test_type1_reads_only_batch_keys_from_a_large_target(self) -> None:
        await self._seed_type1(5000)
        counts = await ScdType1._merge(
            [(1, "n1"), (2, "changed"), (9999, "new")], self.pool, "t", ("id",), ("id", "name")
        )
        self.assertEqual(counts, {"rows_inserted": 1, "rows_updated": 1})
        self.assertLessEqual(sum(self.pool.rows_returned), 2)
        rows = await self.pool.fetch_all("SELECT id, name FROM t WHERE id IN (2, 9999) ORDER BY id")
        self.assertEqual(rows, [(2, "changed"), (9999, "new")])

    async def test_type1_batch_larger_than_one_chunk_matches_whole_table_result(self) -> None:
        await self._seed_type1(3000)
        batch = [(i, f"n{i}" if i % 2 else "x") for i in range(0, 2400)]
        counts = await ScdType1._merge(batch, self.pool, "t", ("id",), ("id", "name"))
        self.assertEqual(counts["rows_inserted"], 0)
        self.assertEqual(counts["rows_updated"], 1200)
        self.assertGreater(len(self.pool.rows_returned), 1)

    async def test_type1_composite_key_with_null_part(self) -> None:
        await self.pool.execute("CREATE TABLE c (a INTEGER, b TEXT, v TEXT)")
        await self.pool.execute_many(
            "INSERT INTO c (a, b, v) VALUES (?, ?, ?)",
            [(1, "x", "old"), (1, None, "old"), (2, "x", "old")],
        )
        counts = await ScdType1._merge(
            [(1, None, "new"), (1, "x", "old")], self.pool, "c", ("a", "b"), ("a", "b", "v")
        )
        self.assertEqual(counts, {"rows_inserted": 0, "rows_updated": 1})

    async def test_type2_reads_only_batch_keys_from_a_large_target(self) -> None:
        await self.pool.execute(
            "CREATE TABLE d (id INTEGER, name TEXT, valid_from TEXT, valid_to TEXT, is_current INT)"
        )
        await self.pool.execute_many(
            "INSERT INTO d VALUES (?, ?, 'a', NULL, 1)", [(i, f"n{i}") for i in range(5000)]
        )
        self.pool.rows_returned.clear()
        counts = await ScdType2._merge(
            [(7, "changed"), (8, "n8")],
            self.pool,
            "d",
            ("id",),
            ("id", "name"),
            "valid_from",
            "valid_to",
            "is_current",
            None,
        )
        self.assertEqual(counts, {"rows_inserted": 1, "rows_expired": 1})
        self.assertLessEqual(sum(self.pool.rows_returned), 2)

    async def test_type7_reads_only_batch_keys_from_a_large_target(self) -> None:
        await self.pool.execute(
            "CREATE TABLE s (scd_id INTEGER, id INTEGER, name TEXT, "
            "valid_from TEXT, valid_to TEXT, is_current INT)"
        )
        await self.pool.execute_many(
            "INSERT INTO s VALUES (?, ?, ?, 'a', NULL, 1)",
            [(i + 1, i, f"n{i}") for i in range(5000)],
        )
        self.pool.rows_returned.clear()
        counts = await ScdType7._merge(
            [(7, "changed"), (8, "n8")],
            self.pool,
            "s",
            ("id",),
            ("id", "name"),
            "scd_id",
            "valid_from",
            "valid_to",
            "is_current",
            None,
        )
        self.assertEqual(counts, {"rows_inserted": 1, "rows_expired": 1})
        self.assertLessEqual(sum(self.pool.rows_returned), 3)

    async def test_fetch_all_collapses_duplicate_keys(self) -> None:
        await self._seed_type1(10)
        rows = await KeyFilteredFetch.fetch_all(
            self.pool, "SELECT id FROM t", ("id",), [(1,), (1,), (2,)]
        )
        self.assertEqual(sorted(rows), [(1,), (2,)])
        self.assertEqual(len(self.pool.rows_returned), 1)
