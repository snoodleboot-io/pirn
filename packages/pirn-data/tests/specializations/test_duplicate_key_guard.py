"""A batch the database would see as duplicate natural keys is refused and rolled back."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.data_vault.data_vault_hub_loader import DataVaultHubLoader
from pirn_data.specializations.data_vault.data_vault_link_loader import DataVaultLinkLoader
from pirn_data.specializations.dimensional.dim_table_load import DimTableLoad
from pirn_data.specializations.scd.scd_type_1 import ScdType1
from pirn_data.specializations.scd.scd_type_2 import ScdType2
from pirn_data.specializations.scd.scd_type_5_mini_dim_with_current import (
    ScdType5MiniDimWithCurrent,
)
from pirn_data.specializations.scd.scd_type_6_hybrid import ScdType6Hybrid
from pirn_data.specializations.scd.scd_type_7 import ScdType7

_BOTH_CASINGS = "SELECT 'abc', 'one' UNION ALL SELECT 'ABC', 'two'"
# Also changes the seeded key, so a refusal must undo that write as well.
_CHANGE_AND_BOTH_CASINGS = f"SELECT 'keep', 'changed' UNION ALL {_BOTH_CASINGS}"


class TestDuplicateKeyGuard(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = SqlitePool(SqliteConfig(database=":memory:"))

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def _assert_refused(self, cls: Any, table: str, arguments: dict[str, Any]) -> None:
        before = await self.pool.fetch_all(f"SELECT * FROM {table}")
        knot = cls(**arguments, _config=KnotConfig(id="guarded"))
        with self.assertRaisesRegex(ValueError, f"{cls.__name__}.*(abc|ABC)"):
            await knot.process(**arguments)
        self.assertEqual(await self.pool.fetch_all(f"SELECT * FROM {table}"), before)

    async def _dim(self, scd_type: int) -> None:
        await self.pool.execute(
            "CREATE TABLE d (sk INTEGER, code TEXT COLLATE NOCASE, name TEXT, "
            "valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )
        await self.pool.execute("INSERT INTO d VALUES (1, 'keep', 'k', 'x', NULL, 1)")
        await self._assert_refused(
            DimTableLoad,
            "d",
            {
                "source_pool": self.pool,
                "source_query": _BOTH_CASINGS,
                "target_pool": self.pool,
                "target_table": "d",
                "natural_key_columns": ("code",),
                "non_key_columns": ("name",),
                "surrogate_key_column": "sk",
                "scd_type": scd_type,
                "valid_from_column": "valid_from",
                "valid_to_column": "valid_to",
                "current_flag_column": "is_current",
            },
        )

    async def test_dim_table_load_type1(self) -> None:
        await self._dim(1)

    async def test_dim_table_load_type2(self) -> None:
        await self._dim(2)

    async def _scd_merge(self, cls: Any, table: str) -> None:
        await self._assert_refused(
            cls,
            table,
            {
                "source_pool": self.pool,
                "source_query": _CHANGE_AND_BOTH_CASINGS,
                "target_pool": self.pool,
                "target_table": table,
                "primary_keys": ("code",),
                "column_names": ("code", "name"),
            },
        )

    async def test_scd_type_1(self) -> None:
        await self.pool.execute("CREATE TABLE d (code TEXT COLLATE NOCASE, name TEXT)")
        await self.pool.execute("INSERT INTO d VALUES ('keep', 'k')")
        await self._scd_merge(ScdType1, "d")

    async def test_scd_type_2(self) -> None:
        await self.pool.execute(
            "CREATE TABLE d (code TEXT COLLATE NOCASE, name TEXT, "
            "valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )
        await self.pool.execute("INSERT INTO d VALUES ('keep', 'k', 'x', NULL, 1)")
        await self._scd_merge(ScdType2, "d")

    async def test_scd_type_7(self) -> None:
        await self.pool.execute(
            "CREATE TABLE d (scd_id INTEGER, code TEXT COLLATE NOCASE, name TEXT, "
            "valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )
        await self.pool.execute("INSERT INTO d VALUES (1, 'keep', 'k', 'x', NULL, 1)")
        await self._scd_merge(ScdType7, "d")

    async def test_hub_loader(self) -> None:
        await self.pool.execute(
            "CREATE TABLE h (hk TEXT COLLATE NOCASE, bk TEXT, ld TEXT, rs TEXT)"
        )
        await self._assert_refused(
            DataVaultHubLoader,
            "h",
            {
                "source_pool": self.pool,
                "source_query": _BOTH_CASINGS,
                "target_pool": self.pool,
                "target_table": "h",
                "hash_key_column": "hk",
                "business_key_columns": ("bk",),
                "load_date_column": "ld",
                "record_source_column": "rs",
                "record_source": "crm",
            },
        )

    async def test_link_loader_against_an_existing_row(self) -> None:
        await self.pool.execute("CREATE TABLE l (lk TEXT COLLATE NOCASE, a TEXT, ld TEXT, rs TEXT)")
        await self.pool.execute("INSERT INTO l VALUES ('ABC', 'old', 'x', 'y')")
        await self._assert_refused(
            DataVaultLinkLoader,
            "l",
            {
                "source_pool": self.pool,
                "source_query": _BOTH_CASINGS,
                "target_pool": self.pool,
                "target_table": "l",
                "link_hash_key_column": "lk",
                "hub_hash_key_columns": ("a",),
                "load_date_column": "ld",
                "record_source_column": "rs",
                "record_source": "crm",
            },
        )

    async def test_scd_type_6(self) -> None:
        await self.pool.execute(
            "CREATE TABLE d (code TEXT COLLATE NOCASE, name TEXT, cur_name TEXT, "
            "prev_name TEXT, valid_from TEXT, valid_to TEXT, is_current INTEGER)"
        )
        await self._assert_refused(
            ScdType6Hybrid,
            "d",
            {
                "source_pool": self.pool,
                "source_query": _BOTH_CASINGS,
                "target_pool": self.pool,
                "target_table": "d",
                "key_columns": ("code",),
                "tracked_columns": ("name",),
                "current_columns": {"name": "cur_name"},
                "previous_columns": {"name": "prev_name"},
            },
        )

    async def test_scd_type_5_mini_dimension(self) -> None:
        await self.pool.execute("CREATE TABLE m (id INTEGER, fk INTEGER, cur INTEGER)")
        await self.pool.execute("INSERT INTO m (id) VALUES (1)")
        await self.pool.execute(
            "CREATE TABLE p (mini_dim_sk INTEGER PRIMARY KEY AUTOINCREMENT, "
            "band TEXT COLLATE NOCASE)"
        )
        await self._assert_refused(
            ScdType5MiniDimWithCurrent,
            "p",
            {
                "source_pool": self.pool,
                "source_query": "SELECT 1, 'abc' UNION ALL SELECT 2, 'ABC'",
                "main_pool": self.pool,
                "main_table": "m",
                "main_key_columns": ("id",),
                "fact_fk_column": "fk",
                "current_mini_dim_sk_column": "cur",
                "mini_pool": self.pool,
                "mini_table": "p",
                "mini_dim_attributes": ("band",),
            },
        )
        self.assertEqual(await self.pool.fetch_all("SELECT * FROM m"), [(1, None, None)])
