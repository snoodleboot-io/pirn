"""Both bridge builders rebuild the bridge in one transaction without per-row statements."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.data_vault.data_vault_bridge_table_builder import (
    DataVaultBridgeTableBuilder,
)
from pirn_data.specializations.dimensional.bridge_table_builder import BridgeTableBuilder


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


class TestBridgeTableBuilderBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        await self.src.execute("CREATE TABLE s (grp INTEGER, l INTEGER, r INTEGER)")
        self.tgt = _CountingPool()
        await self.tgt.execute("CREATE TABLE b (l INTEGER, r INTEGER, w REAL CHECK (w <= 1.0))")
        await self.tgt.execute("INSERT INTO b VALUES (99, 99, 0.5)")
        self.tgt.executes = 0

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _build(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        await self.src.execute_many("INSERT INTO s VALUES (?, ?, ?)", rows)
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT grp, l, r FROM s ORDER BY rowid",
            "target_pool": self.tgt,
            "bridge_table": "b",
            "left_key_columns": ("l",),
            "right_key_columns": ("r",),
            "weight_column": "w",
            "auto_weight": True,
            "group_key_columns": ("grp",),
            "source_columns": ("grp", "l", "r"),
        }
        knot = BridgeTableBuilder(**arguments, _config=KnotConfig(id="bridge"))
        return await knot.process(**arguments)

    async def test_rebuilds_with_group_weights(self) -> None:
        result = await self._build([(1, 1, 10), (1, 1, 11), (2, 2, 12)])
        self.assertEqual(result["rows_inserted"], 3)
        rows = await self.tgt.fetch_all("SELECT l, r, w FROM b ORDER BY r")
        self.assertEqual(rows, [(1, 10, 0.5), (1, 11, 0.5), (2, 12, 1.0)])
        self.assertEqual(self.tgt.executes, 0)

    async def test_failed_insert_keeps_the_old_bridge(self) -> None:
        # Two rows in a group of 1 cannot violate the check; force it with a bad weight.
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT 1, 1, 10, 2.5",
            "target_pool": self.tgt,
            "bridge_table": "b",
            "left_key_columns": ("l",),
            "right_key_columns": ("r",),
            "weight_column": "w",
            "auto_weight": False,
            "group_key_columns": (),
            "source_columns": ("grp", "l", "r", "w"),
        }
        knot = BridgeTableBuilder(**arguments, _config=KnotConfig(id="bridge"))
        with self.assertRaises(sqlite3.IntegrityError):
            await knot.process(**arguments)
        self.assertEqual(await self.tgt.fetch_all("SELECT l, r, w FROM b"), [(99, 99, 0.5)])


class TestDataVaultBridgeTableBuilderBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = _CountingPool()
        await self.src.execute("CREATE TABLE lnk (lk TEXT, a_fk TEXT, b_fk TEXT)")
        await self.src.execute("CREATE TABLE hub_a (hk TEXT, name TEXT)")
        await self.src.execute("CREATE TABLE hub_b (hk TEXT, code TEXT)")
        await self.src.execute_many(
            "INSERT INTO hub_a VALUES (?, ?)", [("a1", "Ann"), ("a2", "Bo")]
        )
        await self.src.execute_many("INSERT INTO hub_b VALUES (?, ?)", [("b1", "X")])
        self.tgt = SqlitePool(SqliteConfig(database=":memory:"))
        await self.tgt.execute(
            "CREATE TABLE br (lk TEXT, name TEXT, code TEXT CHECK (code IS NULL OR code <> 'BAD'))"
        )
        await self.tgt.execute("INSERT INTO br VALUES ('old', 'old', 'old')")

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _build(self) -> dict[str, Any]:
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "target_pool": self.tgt,
            "target_table": "br",
            "link_table": "lnk",
            "link_hash_key_column": "lk",
            "hub_configs": [
                {
                    "hub_table": "hub_a",
                    "hub_hash_key_column": "hk",
                    "link_fk_column": "a_fk",
                    "bridge_columns": ["name"],
                },
                {
                    "hub_table": "hub_b",
                    "hub_hash_key_column": "hk",
                    "link_fk_column": "b_fk",
                    "bridge_columns": ["code"],
                },
            ],
        }
        knot = DataVaultBridgeTableBuilder(**arguments, _config=KnotConfig(id="dvb"))
        return await knot.process(**arguments)

    async def test_joins_hubs_and_null_fills_missing_ones(self) -> None:
        await self.src.execute_many(
            "INSERT INTO lnk VALUES (?, ?, ?)",
            [("l1", "a1", "b1"), ("l2", "a2", "zz"), ("l3", None, "b1"), ("l4", "a1", "b1")],
        )
        self.src.fetches = 0
        result = await self._build()
        self.assertEqual(result["rows_written"], 4)
        self.assertEqual(self.src.fetches, 3)  # link read + one read per hub
        rows = await self.tgt.fetch_all("SELECT lk, name, code FROM br ORDER BY lk")
        self.assertEqual(
            rows,
            [("l1", "Ann", "X"), ("l2", "Bo", None), ("l3", None, "X"), ("l4", "Ann", "X")],
        )

    async def test_failed_insert_keeps_the_old_bridge(self) -> None:
        await self.src.execute("UPDATE hub_b SET code = 'BAD'")
        await self.src.execute_many("INSERT INTO lnk VALUES (?, ?, ?)", [("l1", "a1", "b1")])
        with self.assertRaises(sqlite3.IntegrityError):
            await self._build()
        self.assertEqual(await self.tgt.fetch_all("SELECT lk FROM br"), [("old",)])
