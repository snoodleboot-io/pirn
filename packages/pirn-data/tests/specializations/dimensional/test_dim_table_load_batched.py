"""``DimTableLoad`` applies a batch in one transaction with row-at-a-time results."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.dimensional.dim_table_load import DimTableLoad


class _CountingPool(SqlitePool):
    """A SQLite pool that counts statements issued on it (not inside a transaction)."""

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


def _union(rows: list[tuple[Any, ...]]) -> str:
    def literal(value: Any) -> str:
        return "NULL" if value is None else repr(value)

    return " UNION ALL ".join("SELECT " + ", ".join(literal(v) for v in row) for row in rows)


class TestDimTableLoadBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        self.tgt = _CountingPool()
        await self.tgt.execute(
            "CREATE TABLE d (sk INTEGER, id INTEGER, name TEXT CHECK (name <> 'BAD'), "
            "valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _load(self, rows: list[tuple[Any, ...]], scd_type: int) -> dict[str, Any]:
        knot = DimTableLoad(
            source_pool=self.src,
            source_query=_union(rows),
            target_pool=self.tgt,
            target_table="d",
            natural_key_columns=("id",),
            non_key_columns=("name",),
            surrogate_key_column="sk",
            scd_type=scd_type,
            valid_from_column="valid_from",
            valid_to_column="valid_to",
            current_flag_column="is_current",
            _config=KnotConfig(id="dim"),
        )
        return await knot.process(
            source_pool=self.src,
            source_query=_union(rows),
            target_pool=self.tgt,
            target_table="d",
            natural_key_columns=("id",),
            non_key_columns=("name",),
            surrogate_key_column="sk",
            scd_type=scd_type,
            valid_from_column="valid_from",
            valid_to_column="valid_to",
            current_flag_column="is_current",
        )

    async def test_type1_statement_count_does_not_grow_with_the_batch(self) -> None:
        await self._load([(i, f"n{i}") for i in range(300)], 1)
        self.tgt.fetches = self.tgt.executes = 0
        result = await self._load([(i, f"m{i}") for i in range(300)], 1)
        self.assertEqual(result["rows_updated"], 300)
        # next-surrogate read + one key read; the writes run on the transaction.
        self.assertLessEqual(self.tgt.fetches, 3)
        self.assertEqual(self.tgt.executes, 0)

    async def test_type1_repeated_key_inserts_then_updates_with_sequential_surrogates(self) -> None:
        result = await self._load([(1, "a"), (2, "b"), (1, "c"), (3, "d")], 1)
        self.assertEqual(
            result, {"succeeded": True, "target_table": "d", "rows_inserted": 3, "rows_updated": 1}
        )
        rows = await self.tgt.fetch_all("SELECT sk, id, name FROM d ORDER BY sk")
        self.assertEqual(rows, [(1, 1, "c"), (2, 2, "b"), (3, 3, "d")])

    async def test_type1_null_key_never_matches_so_each_row_inserts(self) -> None:
        result = await self._load([(None, "a"), (None, "b")], 1)
        self.assertEqual(result["rows_inserted"], 2)
        result = await self._load([(None, "a")], 1)
        self.assertEqual(result["rows_inserted"], 1)

    async def test_type2_versions_changed_rows_and_skips_unchanged(self) -> None:
        await self._load([(1, "a"), (2, "b")], 2)
        result = await self._load([(1, "a"), (2, "B"), (3, "c")], 2)
        self.assertEqual(result["rows_inserted"], 2)
        self.assertEqual(result["rows_closed"], 1)
        rows = await self.tgt.fetch_all(
            "SELECT sk, id, name, is_current, valid_to IS NULL FROM d ORDER BY sk"
        )
        self.assertEqual(
            rows,
            [(1, 1, "a", 1, 1), (2, 2, "b", 0, 0), (3, 2, "B", 1, 1), (4, 3, "c", 1, 1)],
        )

    async def test_type2_repeated_key_leaves_earlier_row_closed(self) -> None:
        await self._load([(1, "a")], 2)
        result = await self._load([(1, "b"), (1, "b"), (1, "c")], 2)
        self.assertEqual(result["rows_inserted"], 2)
        self.assertEqual(result["rows_closed"], 2)
        rows = await self.tgt.fetch_all(
            "SELECT sk, name, is_current, valid_to IS NULL FROM d ORDER BY sk"
        )
        self.assertEqual(rows, [(1, "a", 0, 0), (2, "b", 0, 0), (3, "c", 1, 1)])

    async def test_type2_failure_part_way_leaves_the_dimension_untouched(self) -> None:
        await self._load([(1, "a")], 2)
        with self.assertRaises(sqlite3.IntegrityError):
            await self._load([(1, "b"), (2, "BAD")], 2)
        rows = await self.tgt.fetch_all("SELECT sk, id, name, is_current FROM d")
        self.assertEqual(rows, [(1, 1, "a", 1)])

    async def test_type1_failure_part_way_leaves_the_dimension_untouched(self) -> None:
        await self._load([(1, "a")], 1)
        with self.assertRaises(sqlite3.IntegrityError):
            await self._load([(2, "x"), (3, "BAD")], 1)
        self.assertEqual(await self.tgt.fetch_all("SELECT sk, id, name FROM d"), [(1, 1, "a")])
