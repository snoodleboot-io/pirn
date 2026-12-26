"""Hub and link loaders read existing keys once and insert the batch atomically."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.data_vault.data_vault_hub_loader import DataVaultHubLoader
from pirn_data.specializations.data_vault.data_vault_link_loader import DataVaultLinkLoader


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


class TestDataVaultLoadersBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.src = SqlitePool(SqliteConfig(database=":memory:"))
        await self.src.execute("CREATE TABLE s (hk TEXT, bk TEXT)")
        self.tgt = _CountingPool()
        await self.tgt.execute(
            "CREATE TABLE hub (hk TEXT, bk TEXT CHECK (bk <> 'BAD'), ld TEXT, rs TEXT)"
        )
        await self.tgt.execute(
            "CREATE TABLE link (lk TEXT, a TEXT CHECK (a <> 'BAD'), ld TEXT, rs TEXT)"
        )

    async def asyncTearDown(self) -> None:
        await self.src.close()
        await self.tgt.close()

    async def _hub(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        await self.src.execute("DELETE FROM s")
        await self.src.execute_many("INSERT INTO s VALUES (?, ?)", rows)
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT hk, bk FROM s ORDER BY rowid",
            "target_pool": self.tgt,
            "target_table": "hub",
            "hash_key_column": "hk",
            "business_key_columns": ("bk",),
            "load_date_column": "ld",
            "record_source_column": "rs",
            "record_source": "crm",
        }
        knot = DataVaultHubLoader(**arguments, _config=KnotConfig(id="hub"))
        return await knot.process(**arguments)

    async def _link(self, rows: list[tuple[Any, ...]]) -> dict[str, Any]:
        await self.src.execute("DELETE FROM s")
        await self.src.execute_many("INSERT INTO s VALUES (?, ?)", rows)
        arguments: dict[str, Any] = {
            "source_pool": self.src,
            "source_query": "SELECT hk, bk FROM s ORDER BY rowid",
            "target_pool": self.tgt,
            "target_table": "link",
            "link_hash_key_column": "lk",
            "hub_hash_key_columns": ("a",),
            "load_date_column": "ld",
            "record_source_column": "rs",
            "record_source": "crm",
        }
        knot = DataVaultLinkLoader(**arguments, _config=KnotConfig(id="link"))
        return await knot.process(**arguments)

    async def test_hub_skips_existing_and_repeated_keys(self) -> None:
        await self._hub([("h1", "a")])
        result = await self._hub([("h1", "a"), ("h2", "b"), ("h2", "b2"), ("h3", "c")])
        self.assertEqual(result["rows_inserted"], 2)
        rows = await self.tgt.fetch_all("SELECT hk, bk FROM hub ORDER BY hk")
        self.assertEqual(rows, [("h1", "a"), ("h2", "b"), ("h3", "c")])

    async def test_hub_null_key_is_inserted_every_time(self) -> None:
        await self._hub([(None, "a"), (None, "b")])
        result = await self._hub([(None, "c")])
        self.assertEqual(result["rows_inserted"], 1)
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM hub"), [(3,)])

    async def test_hub_statement_count_does_not_grow_with_the_batch(self) -> None:
        await self._hub([(f"h{i}", "x") for i in range(100)])
        self.tgt.fetches = self.tgt.executes = 0
        result = await self._hub([(f"h{i}", "x") for i in range(100, 400)])
        self.assertEqual(result["rows_inserted"], 300)
        self.assertEqual(self.tgt.fetches, 1)
        self.assertEqual(self.tgt.executes, 0)

    async def test_hub_batch_larger_than_one_key_chunk(self) -> None:
        await self._hub([(f"h{i}", "x") for i in range(0, 1200, 2)])
        result = await self._hub([(f"h{i}", "x") for i in range(1200)])
        self.assertEqual(result["rows_inserted"], 600)

    async def test_hub_failed_insert_leaves_the_hub_empty(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self._hub([("h1", "a"), ("h2", "BAD")])
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM hub"), [(0,)])

    async def test_link_skips_existing_and_repeated_keys(self) -> None:
        await self._link([("l1", "a")])
        result = await self._link([("l1", "a"), ("l2", "b"), ("l2", "b"), ("l3", "c")])
        self.assertEqual(result["rows_inserted"], 2)
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM link"), [(3,)])

    async def test_link_failed_insert_leaves_the_link_untouched(self) -> None:
        with self.assertRaises(sqlite3.IntegrityError):
            await self._link([("l1", "a"), ("l2", "BAD")])
        self.assertEqual(await self.tgt.fetch_all("SELECT COUNT(*) FROM link"), [(0,)])
