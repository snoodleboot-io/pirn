"""``ScdType5MiniDimWithCurrent`` and ``ScdType6Hybrid`` apply a batch with row-at-a-time results."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.scd.scd_type_5_mini_dim_with_current import (
    ScdType5MiniDimWithCurrent,
)
from pirn_data.specializations.scd.scd_type_6_hybrid import ScdType6Hybrid


def _union(rows: list[tuple[Any, ...]]) -> str:
    def literal(value: Any) -> str:
        return "NULL" if value is None else repr(value)

    return " UNION ALL ".join("SELECT " + ", ".join(literal(v) for v in row) for row in rows)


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


class TestScdType6Batched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        self.tgt = _CountingPool()
        await self.tgt.execute(
            "CREATE TABLE d (id INTEGER, name TEXT CHECK (name <> 'BAD'), cur_name TEXT, "
            "prev_name TEXT, valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _load(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": _union(rows),
            "target_pool": self.tgt,
            "target_table": "d",
            "key_columns": ("id",),
            "tracked_columns": ("name",),
            "current_columns": {"name": "cur_name"},
            "previous_columns": {"name": "prev_name"},
        }
        knot = ScdType6Hybrid(**arguments, _config=KnotConfig(id="scd6"))
        return await knot.process(**arguments)

    async def _state(self) -> list[tuple[Any, ...]]:
        return await self.tgt.fetch_all(
            "SELECT id, name, cur_name, prev_name, is_current, valid_to IS NULL "
            "FROM d ORDER BY rowid"
        )

    async def test_change_closes_inserts_and_backfills_every_version(self) -> None:
        await self._load([(1, "a"), (2, "x")])
        result = await self._load([(1, "b"), (2, "x")])
        self.assertEqual(result["rows_inserted"], 1)
        self.assertEqual(result["rows_closed"], 1)
        self.assertEqual(
            await self._state(),
            [
                (1, "a", "b", None, 0, 0),
                (2, "x", "x", None, 1, 1),
                (1, "b", "b", "a", 1, 1),
            ],
        )

    async def test_repeated_key_chains_versions_and_backfills_the_last_value(self) -> None:
        await self._load([(1, "a")])
        result = await self._load([(1, "b"), (1, "b"), (1, "c")])
        self.assertEqual(result["rows_inserted"], 2)
        self.assertEqual(result["rows_closed"], 2)
        self.assertEqual(
            await self._state(),
            [
                (1, "a", "c", None, 0, 0),
                (1, "b", "c", "a", 0, 0),
                (1, "c", "c", "b", 1, 1),
            ],
        )

    async def test_new_key_repeated_in_one_batch(self) -> None:
        result = await self._load([(1, "a"), (1, "b")])
        self.assertEqual(result["rows_inserted"], 2)
        self.assertEqual(result["rows_closed"], 1)
        self.assertEqual(await self._state(), [(1, "a", "b", None, 0, 0), (1, "b", "b", "a", 1, 1)])

    async def test_statement_count_does_not_grow_with_the_batch(self) -> None:
        await self._load([(i, "a") for i in range(200)])
        self.tgt.fetches = self.tgt.executes = 0
        result = await self._load([(i, "b") for i in range(200)])
        self.assertEqual(result["rows_closed"], 200)
        self.assertEqual(self.tgt.fetches, 1)
        self.assertEqual(self.tgt.executes, 0)

    async def test_failed_insert_leaves_the_dimension_untouched(self) -> None:
        await self._load([(1, "a")])
        with self.assertRaises(sqlite3.IntegrityError):
            await self._load([(1, "b"), (2, "BAD")])
        self.assertEqual(await self._state(), [(1, "a", "a", None, 1, 1)])


class TestScdType5Batched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        self.main = _CountingPool()
        await self.main.execute("CREATE TABLE m (id INTEGER, mini_sk INTEGER, cur_sk INTEGER)")
        await self.main.execute_many("INSERT INTO m (id) VALUES (?)", [(i,) for i in range(50)])
        self.mini = _CountingPool()
        await self.mini.execute(
            "CREATE TABLE p (mini_dim_sk INTEGER PRIMARY KEY AUTOINCREMENT, band TEXT, tier TEXT)"
        )

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.main.close()
        await self.mini.close()

    async def _load(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": _union(rows),
            "main_pool": self.main,
            "main_table": "m",
            "main_key_columns": ("id",),
            "fact_fk_column": "mini_sk",
            "current_mini_dim_sk_column": "cur_sk",
            "mini_pool": self.mini,
            "mini_table": "p",
            "mini_dim_attributes": ("band", "tier"),
        }
        knot = ScdType5MiniDimWithCurrent(**arguments, _config=KnotConfig(id="scd5"))
        return await knot.process(**arguments)

    async def test_reuses_known_combinations_and_inserts_each_new_one_once(self) -> None:
        await self._load([(0, "a", "x")])
        rows = [(1, "a", "x"), (2, "b", "x"), (3, "b", "x"), (4, "c", "y"), (5, "a", "x")]
        result = await self._load(rows)
        self.assertEqual(result["mini_dim_reused"], 3)
        self.assertEqual(result["mini_dim_inserted"], 2)
        sks = await self.main.fetch_all(
            "SELECT id, mini_sk, cur_sk FROM m WHERE id BETWEEN 1 AND 5"
        )
        self.assertEqual(sks, [(1, 1, 1), (2, 2, 2), (3, 2, 2), (4, 3, 3), (5, 1, 1)])

    async def test_null_attribute_never_matches_so_each_row_inserts(self) -> None:
        result = await self._load([(1, None, "x"), (2, None, "x")])
        self.assertEqual(result["mini_dim_inserted"], 2)
        self.assertEqual(result["mini_dim_reused"], 0)

    async def test_main_updates_do_not_issue_a_statement_per_row(self) -> None:
        await self._load([(0, "a", "x")])
        self.main.fetches = self.main.executes = 0
        await self._load([(i, "a", "x") for i in range(50)])
        self.assertEqual(self.main.executes, 0)
