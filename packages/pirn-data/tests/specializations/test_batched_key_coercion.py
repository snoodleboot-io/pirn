"""Batched loaders let the database decide which keys match, as per-row lookups did."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.data_vault.data_vault_hub_loader import DataVaultHubLoader
from pirn_data.specializations.dimensional.dim_table_load import DimTableLoad
from pirn_data.specializations.key_filtered_fetch import KeyFilteredFetch


class TestBatchedKeyCoercion(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = SqlitePool(SqliteConfig(database=":memory:"))

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def test_text_source_key_matches_an_integer_column(self) -> None:
        await self.pool.execute("CREATE TABLE d (sk INTEGER, id INTEGER, name TEXT)")
        await self.pool.execute("INSERT INTO d VALUES (1, 1, 'old')")
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "source_query": "SELECT '1', 'new' UNION ALL SELECT '2', 'two'",
            "target_pool": self.pool,
            "target_table": "d",
            "natural_key_columns": ("id",),
            "non_key_columns": ("name",),
            "surrogate_key_column": "sk",
            "scd_type": 1,
            "valid_from_column": "valid_from",
            "valid_to_column": "valid_to",
            "current_flag_column": "is_current",
        }
        knot = DimTableLoad(**arguments, _config=KnotConfig(id="dim"))

        result = await knot.process(**arguments)

        self.assertEqual((result["rows_inserted"], result["rows_updated"]), (1, 1))
        self.assertEqual(
            await self.pool.fetch_all("SELECT sk, id, name FROM d ORDER BY sk"),
            [(1, 1, "new"), (2, 2, "two")],
        )

    async def test_integer_source_key_matches_a_text_column(self) -> None:
        await self.pool.execute("CREATE TABLE h (hk TEXT, bk TEXT, ld TEXT, rs TEXT)")
        await self.pool.execute("INSERT INTO h VALUES ('1', 'a', 'x', 'y')")
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "source_query": "SELECT 1, 'a'",
            "target_pool": self.pool,
            "target_table": "h",
            "hash_key_column": "hk",
            "business_key_columns": ("bk",),
            "load_date_column": "ld",
            "record_source_column": "rs",
            "record_source": "crm",
        }
        knot = DataVaultHubLoader(**arguments, _config=KnotConfig(id="hub"))

        result = await knot.process(**arguments)

        self.assertEqual(result["rows_inserted"], 0)

    async def test_case_insensitive_collation_is_honoured(self) -> None:
        await self.pool.execute("CREATE TABLE c (code TEXT COLLATE NOCASE, v INTEGER)")
        await self.pool.execute("INSERT INTO c VALUES ('ABC', 7)")

        found = await KeyFilteredFetch.fetch_by_key(
            self.pool, "SELECT code, v FROM c", ("code",), [("abc",), ("zzz",)]
        )

        self.assertEqual(found, {("abc",): (7,)})
