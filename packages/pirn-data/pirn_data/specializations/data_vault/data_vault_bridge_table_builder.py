"""``DataVaultBridgeTableBuilder`` — Bridge table builder for Data Vault.

A Bridge table **pre-joins** one or more Links and their associated Hubs
into a flat foreign-key structure that BI tools expecting a star schema
can consume directly.  Each row in the Bridge corresponds to one
relationship instance and carries the natural business keys (or surrogate
IDs) from every participating Hub alongside the Link's own hash key.

The Bridge is a **derived** table: it is truncated and rebuilt on every
run from the Link and Hub tables in the vault.

Algorithm:
    1. Receive resolved ``source_pool``, ``target_pool``, ``target_table``,
       ``link_table``, ``link_hash_key_column``, and ``hub_configs``
       in ``process()``.
    2. Validate all inputs: pool types, non-empty strings, identifier safety,
       and required keys in each hub config dict.
    3. Fetch all rows from the Link table.
    4. For each participating Hub, read the bridge columns of the hub rows the
       Link rows reference once (chunked ``IN`` filters).
    5. Build one Bridge row per Link row from those maps (NULL-filling any
       missing Hub rows).
    6. In one transaction on the target, DELETE FROM the Bridge table and
       INSERT all rows with one ``execute_many``; a failure leaves the old
       Bridge in place.
    7. Return a summary dict with ``succeeded``, ``target_table``,
       and ``rows_written``.

References:
    [1] Linstedt & Olschimke — *Building a Scalable Data Warehouse with Data Vault 2.0*
        (2015), Chapter 9: Bridge tables.
    [2] pirn — DatabaseConnectionPool interface:
        pirn/connectors/database_connection_pool.py
    [3] pirn — IdentifierValidator (SQL injection guard):
        pirn_data/identifier_validator.py
"""

from __future__ import annotations

from typing import Any

from pirn.connectors.database_connection_pool import DatabaseConnectionPool
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_data.identifier_validator import IdentifierValidator
from pirn_data.pool_validator import PoolValidator
from pirn_data.specializations.key_filtered_fetch import KeyFilteredFetch


class DataVaultBridgeTableBuilder(Knot):
    """Rebuild a Bridge table by flattening a Link + Hub chain into star-schema FKs."""

    def __init__(
        self,
        *,
        source_pool: Knot | DatabaseConnectionPool,
        target_pool: Knot | DatabaseConnectionPool,
        target_table: Knot | str,
        link_table: Knot | str,
        link_hash_key_column: Knot | str,
        hub_configs: Knot | Any,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            source_pool=source_pool,
            target_pool=target_pool,
            target_table=target_table,
            link_table=link_table,
            link_hash_key_column=link_hash_key_column,
            hub_configs=hub_configs,
            _config=_config,
            **kwargs,
        )

    @staticmethod
    async def _hub_rows_by_key(
        hub_cfg: dict[str, Any],
        link_rows: list[Any],
        fk_position: int,
        source_pool: DatabaseConnectionPool,
    ) -> dict[Any, tuple[Any, ...]]:
        """Read the bridge columns of every hub row the link rows reference, once.

        A NULL foreign key is never looked up (``= NULL`` matches nothing), so
        that link row's hub columns are NULL-filled. When a hash key matches
        several hub rows the first one returned wins.
        """
        hash_key_column = hub_cfg["hub_hash_key_column"]
        bridge_columns = hub_cfg["bridge_columns"]
        hub_fks = [(row[fk_position],) for row in link_rows if row[fk_position] is not None]
        found = await KeyFilteredFetch.fetch_all(
            source_pool,
            f"SELECT {hash_key_column}, {', '.join(bridge_columns)} FROM {hub_cfg['hub_table']}",
            (hash_key_column,),
            hub_fks,
        )
        by_key: dict[Any, tuple[Any, ...]] = {}
        for found_row in found:
            by_key.setdefault(found_row[0], tuple(found_row[1:]))
        return by_key

    async def process(
        self,
        *,
        source_pool: Any,
        target_pool: Any,
        target_table: Any,
        link_table: Any,
        link_hash_key_column: Any,
        hub_configs: Any,
        **_: Any,
    ) -> dict[str, Any]:
        PoolValidator.validate_pools(
            "DataVaultBridgeTableBuilder",
            source_pool=source_pool,
            target_pool=target_pool,
        )
        for label, value in (
            ("target_table", target_table),
            ("link_table", link_table),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"DataVaultBridgeTableBuilder: {label} must be a non-empty string")
        if not isinstance(link_hash_key_column, str) or not link_hash_key_column:
            raise ValueError(
                "DataVaultBridgeTableBuilder: link_hash_key_column must be a non-empty string"
            )
        IdentifierValidator.validate_column("target_table", target_table)
        IdentifierValidator.validate_column("link_table", link_table)
        IdentifierValidator.validate_column("link_hash_key_column", link_hash_key_column)
        if not hub_configs:
            raise ValueError("DataVaultBridgeTableBuilder: hub_configs must be non-empty")
        validated_hub_configs: list[dict[str, Any]] = []
        for idx, cfg in enumerate(hub_configs):
            for required_key in (
                "hub_table",
                "hub_hash_key_column",
                "link_fk_column",
                "bridge_columns",
            ):
                if required_key not in cfg or not cfg[required_key]:
                    raise ValueError(
                        f"DataVaultBridgeTableBuilder: hub_configs[{idx}] "
                        f"missing required key {required_key!r}"
                    )
            IdentifierValidator.validate_column(f"hub_configs[{idx}].hub_table", cfg["hub_table"])
            IdentifierValidator.validate_column(
                f"hub_configs[{idx}].hub_hash_key_column", cfg["hub_hash_key_column"]
            )
            IdentifierValidator.validate_column(
                f"hub_configs[{idx}].link_fk_column", cfg["link_fk_column"]
            )
            bridge_cols = list(cfg["bridge_columns"])
            IdentifierValidator.validate_columns(f"hub_configs[{idx}].bridge_columns", bridge_cols)
            validated_hub_configs.append(
                {
                    "hub_table": cfg["hub_table"],
                    "hub_hash_key_column": cfg["hub_hash_key_column"],
                    "link_fk_column": cfg["link_fk_column"],
                    "bridge_columns": bridge_cols,
                }
            )
        link_rows = await source_pool.fetch_all(
            f"SELECT {link_hash_key_column}, "
            + ", ".join(c["link_fk_column"] for c in validated_hub_configs)
            + f" FROM {link_table}"
        )
        hub_maps = [
            await DataVaultBridgeTableBuilder._hub_rows_by_key(
                hub_cfg, link_rows, position, source_pool
            )
            for position, hub_cfg in enumerate(validated_hub_configs, start=1)
        ]
        all_bridge_cols = [link_hash_key_column]
        for hub_cfg in validated_hub_configs:
            all_bridge_cols.extend(hub_cfg["bridge_columns"])
        col_list = ", ".join(all_bridge_cols)
        placeholders = ", ".join(["?"] * len(all_bridge_cols))
        insert_sql = f"INSERT INTO {target_table} ({col_list}) VALUES ({placeholders})"
        bridge_rows: list[tuple[Any, ...]] = []
        for link_row in link_rows:
            bridge_values: list[Any] = [link_row[0]]
            for hub_cfg, hub_map, hub_fk in zip(
                validated_hub_configs, hub_maps, link_row[1:], strict=False
            ):
                hub_values = hub_map.get(hub_fk) if hub_fk is not None else None
                if hub_values is not None:
                    bridge_values.extend(hub_values)
                else:
                    bridge_values.extend([None] * len(hub_cfg["bridge_columns"]))
            bridge_rows.append(tuple(bridge_values))
        async with target_pool.transaction() as transaction:
            await transaction.execute(f"DELETE FROM {target_table}")
            if bridge_rows:
                await transaction.execute_many(insert_sql, bridge_rows)
        rows_written = len(bridge_rows)
        return {
            "succeeded": True,
            "target_table": target_table,
            "rows_written": rows_written,
        }
