"""The model knots and ``GeoEnricher`` write their rows with one ``execute_many``."""

from __future__ import annotations

import sqlite3
import unittest
from collections.abc import Iterable
from typing import Any

from pirn.connectors.databases.sqlite_config import SqliteConfig
from pirn.connectors.databases.sqlite_pool import SqlitePool
from pirn.core.knot_config import KnotConfig

from pirn_data.specializations.analytics_engineering.intermediate_model_knot import (
    IntermediateModelKnot,
)
from pirn_data.specializations.analytics_engineering.mart_model_knot import MartModelKnot
from pirn_data.specializations.analytics_engineering.staging_model_knot import StagingModelKnot
from pirn_data.specializations.feature_engineering.geo_enricher import GeoEnricher


class _CountingPool(SqlitePool):
    def __init__(self) -> None:
        super().__init__(SqliteConfig(database=":memory:"))
        self.executes = 0

    async def execute(self, query: str, parameters: Iterable[Any] | None = None) -> Any:
        self.executes += 1
        return await super().execute(query, parameters)


class TestModelKnotsBatched(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.pool = _CountingPool()
        await self.pool.execute("CREATE TABLE a (id INTEGER, grp TEXT, v INTEGER)")
        await self.pool.execute("CREATE TABLE b (id INTEGER, label TEXT)")
        await self.pool.execute_many(
            "INSERT INTO a VALUES (?, ?, ?)", [(i, f"g{i % 3}", i) for i in range(300)]
        )
        await self.pool.execute_many(
            "INSERT INTO b VALUES (?, ?)", [(i, f"l{i}") for i in range(300)]
        )
        self.pool.executes = 0

    async def asyncTearDown(self) -> None:
        await self.pool.close()

    async def test_staging_writes_every_row_without_per_row_statements(self) -> None:
        await self.pool.execute("CREATE TABLE stg (key INTEGER, val INTEGER, _loaded_at TEXT)")
        self.pool.executes = 0
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "source_query": "SELECT id, v FROM a ORDER BY id",
            "target_pool": self.pool,
            "target_table": "stg",
            "column_map": {"id": "key", "v": "val"},
        }
        knot = StagingModelKnot(**arguments, _config=KnotConfig(id="stg"))
        result = await knot.process(**arguments)
        self.assertEqual(result["rows_written"], 300)
        self.assertEqual(self.pool.executes, 0)
        counts = await self.pool.fetch_all("SELECT COUNT(*), COUNT(_loaded_at) FROM stg")
        self.assertEqual(counts, [(300, 300)])

    async def test_staging_failure_writes_nothing(self) -> None:
        await self.pool.execute("CREATE TABLE stg (key INTEGER CHECK (key < 200), _loaded_at TEXT)")
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "source_query": "SELECT id FROM a ORDER BY id",
            "target_pool": self.pool,
            "target_table": "stg",
            "column_map": {"id": "key"},
        }
        knot = StagingModelKnot(**arguments, _config=KnotConfig(id="stg"))
        with self.assertRaises(sqlite3.IntegrityError):
            await knot.process(**arguments)
        self.assertEqual(await self.pool.fetch_all("SELECT COUNT(*) FROM stg"), [(0,)])

    async def test_intermediate_writes_the_join_in_one_statement(self) -> None:
        await self.pool.execute("CREATE TABLE inter (id INTEGER, label TEXT)")
        self.pool.executes = 0
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "left_table": "a",
            "right_table": "b",
            "join_type": "inner",
            "join_condition": "a.id = b.id",
            "select_expression": "a.id, b.label",
            "target_pool": self.pool,
            "target_table": "inter",
        }
        knot = IntermediateModelKnot(**arguments, _config=KnotConfig(id="inter"))
        result = await knot.process(**arguments)
        self.assertEqual(result["rows_written"], 300)
        self.assertEqual(self.pool.executes, 0)

    async def test_mart_writes_the_aggregates_in_one_statement(self) -> None:
        await self.pool.execute("CREATE TABLE mart (grp TEXT, total INTEGER)")
        self.pool.executes = 0
        arguments: dict[str, Any] = {
            "source_pool": self.pool,
            "source_table": "a",
            "group_by_columns": ("grp",),
            "metric_expressions": ("SUM(v)",),
            "target_pool": self.pool,
            "target_table": "mart",
        }
        knot = MartModelKnot(**arguments, _config=KnotConfig(id="mart"))
        result = await knot.process(**arguments)
        self.assertEqual(result["rows_written"], 3)
        self.assertEqual(self.pool.executes, 0)

    async def test_geo_enricher_inserts_in_one_transaction(self) -> None:
        await self.pool.execute("CREATE TABLE pts (id INTEGER, lat REAL, lon REAL)")
        await self.pool.execute(
            "CREATE TABLE geo (lat_min REAL, lat_max REAL, lon_min REAL, lon_max REAL, "
            "country TEXT, region TEXT, timezone TEXT)"
        )
        await self.pool.execute("INSERT INTO geo VALUES (0, 90, 0, 90, 'XX', 'R', 'T')")
        await self.pool.execute_many(
            "INSERT INTO pts VALUES (?, ?, ?)", [(i, 10.0, 10.0) for i in range(200)]
        )
        await self.pool.execute(
            "CREATE TABLE out (id INTEGER, lat REAL, lon REAL, "
            "country TEXT, region TEXT, timezone TEXT)"
        )
        self.pool.executes = 0
        arguments: dict[str, Any] = {
            "pool": self.pool,
            "source_table": "pts",
            "target_table": "out",
            "lookup_table": "geo",
            "lat_column": "lat",
            "lon_column": "lon",
            "ip_column": "",
        }
        knot = GeoEnricher(**arguments, _config=KnotConfig(id="geo"))
        result = await knot.process(**arguments)
        self.assertEqual(result["rows_enriched"], 200)
        self.assertEqual(self.pool.executes, 0)
