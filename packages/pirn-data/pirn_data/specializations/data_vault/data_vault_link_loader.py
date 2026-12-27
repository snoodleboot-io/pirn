"""``DataVaultLinkLoader`` — insert-only loader for Data Vault Link entities.

A Link records **relationships** between two or more Hub entities.  Each
row carries:

* a composite hash key (hash of all participating hub hash keys concatenated
  in a canonical order),
* one hash key column per participating Hub,
* ``load_date`` — the UTC ISO-8601 timestamp of the batch that first saw
  this combination,
* ``record_source`` — the system-of-record label for that batch.

Algorithm:
    1. Receive resolved ``source_pool``, ``source_query``, ``target_pool``,
       ``target_table``, ``link_hash_key_column``, ``hub_hash_key_columns``,
       ``load_date_column``, ``record_source_column``, and ``record_source``
       in ``process()``.
    2. Validate all inputs: pool types, non-empty strings, identifier safety,
       and column disjointness against the envelope columns.
    3. Fetch all rows from the source via ``source_pool.fetch_all``.
    4. Read which of the batch's link hash keys already exist in the target once (chunked
       ``IN`` filters).
    5. If present, skip (insert-only; no updates ever).
    6. Otherwise, queue the new link row with current UTC ``load_date`` and
       the supplied ``record_source``; a key repeated in the batch is queued once.
       All queued rows go in one ``execute_many`` inside one transaction.
    7. Return a summary dict with ``succeeded``, ``target_table``,
       and ``rows_inserted``.

Before the transaction commits, ``DuplicateKeyGuard`` checks that no inserted
natural key is on more than one row (current rows for history tables) and
raises ``ValueError``, rolling the batch back, if one is.

References:
    [1] Linstedt & Olschimke — *Building a Scalable Data Warehouse with Data Vault 2.0*
        (2015), Chapter 6: Link tables.
    [2] pirn — DatabaseConnectionPool interface:
        pirn/connectors/database_connection_pool.py
    [3] pirn — IdentifierValidator (SQL injection guard):
        pirn_data/identifier_validator.py
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pirn.connectors.database_connection_pool import DatabaseConnectionPool
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_data.identifier_validator import IdentifierValidator
from pirn_data.pool_validator import PoolValidator
from pirn_data.specializations.duplicate_key_guard import DuplicateKeyGuard
from pirn_data.specializations.key_filtered_fetch import KeyFilteredFetch


class DataVaultLinkLoader(Knot):
    """Insert-only loader that adds new relationship rows to a Data Vault Link."""

    def __init__(
        self,
        *,
        source_pool: Knot | DatabaseConnectionPool,
        source_query: Knot | str,
        target_pool: Knot | DatabaseConnectionPool,
        target_table: Knot | str,
        link_hash_key_column: Knot | str,
        hub_hash_key_columns: Knot | tuple[str, ...],
        load_date_column: Knot | str,
        record_source_column: Knot | str,
        record_source: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            source_pool=source_pool,
            source_query=source_query,
            target_pool=target_pool,
            target_table=target_table,
            link_hash_key_column=link_hash_key_column,
            hub_hash_key_columns=hub_hash_key_columns,
            load_date_column=load_date_column,
            record_source_column=record_source_column,
            record_source=record_source,
            _config=_config,
            **kwargs,
        )

    @staticmethod
    def _insert_query(
        target_table: str,
        source_columns: tuple[str, ...],
        load_date_column: str,
        record_source_column: str,
    ) -> str:
        all_cols = [*source_columns, load_date_column, record_source_column]
        col_list = ", ".join(all_cols)
        placeholders = ", ".join(["?"] * len(all_cols))
        return f"INSERT INTO {target_table} ({col_list}) VALUES ({placeholders})"

    async def process(
        self,
        *,
        source_pool: Any,
        source_query: Any,
        target_pool: Any,
        target_table: Any,
        link_hash_key_column: Any,
        hub_hash_key_columns: Any,
        load_date_column: Any,
        record_source_column: Any,
        record_source: Any,
        **_: Any,
    ) -> dict[str, Any]:
        PoolValidator.validate_pools(
            "DataVaultLinkLoader",
            source_pool=source_pool,
            target_pool=target_pool,
        )
        for label, value in (
            ("source_query", source_query),
            ("target_table", target_table),
            ("record_source", record_source),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"DataVaultLinkLoader: {label} must be a non-empty string")
        for label, value in (
            ("link_hash_key_column", link_hash_key_column),
            ("load_date_column", load_date_column),
            ("record_source_column", record_source_column),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"DataVaultLinkLoader: {label} must be a non-empty string")
        IdentifierValidator.validate_column("target_table", target_table)
        IdentifierValidator.validate_column("link_hash_key_column", link_hash_key_column)
        IdentifierValidator.validate_column("load_date_column", load_date_column)
        IdentifierValidator.validate_column("record_source_column", record_source_column)
        hub_hk_tuple = tuple(hub_hash_key_columns)
        IdentifierValidator.validate_columns("hub_hash_key_columns", hub_hk_tuple)
        envelope = {load_date_column, record_source_column, link_hash_key_column}
        clash = set(hub_hk_tuple) & envelope
        if clash:
            raise ValueError(
                f"DataVaultLinkLoader: hub_hash_key_columns clash with envelope "
                f"columns: {sorted(clash)!r}"
            )
        source_columns = (link_hash_key_column, *hub_hk_tuple)
        source_rows = await source_pool.fetch_all(source_query)
        load_date = datetime.now(UTC).isoformat()
        row_dicts = [dict(zip(source_columns, row, strict=False)) for row in source_rows]
        batch_keys = [(row_dict[link_hash_key_column],) for row_dict in row_dicts]
        # A NULL key never matches a stored row (``= NULL`` is never true), so it
        # is neither looked up nor remembered: every such row is inserted.
        existing = await KeyFilteredFetch.fetch_by_key(
            target_pool,
            f"SELECT {link_hash_key_column} FROM {target_table}",
            (link_hash_key_column,),
            [key for key in batch_keys if key[0] is not None],
        )
        known = {key[0] for key in existing}
        insert_q = DataVaultLinkLoader._insert_query(
            target_table, source_columns, load_date_column, record_source_column
        )
        new_rows: list[tuple[Any, ...]] = []
        for row_dict in row_dicts:
            link_hk = row_dict[link_hash_key_column]
            if link_hk in known:
                continue
            if link_hk is not None:
                known.add(link_hk)
            values = tuple(row_dict[c] for c in source_columns)
            new_rows.append((*values, load_date, record_source))
        if new_rows:
            async with target_pool.transaction() as transaction:
                await transaction.execute_many(insert_q, new_rows)
                # The hash key is the first column of every queued row.
                await DuplicateKeyGuard.check(
                    transaction,
                    "DataVaultLinkLoader",
                    target_table,
                    (link_hash_key_column,),
                    [(row[0],) for row in new_rows],
                )
        rows_inserted = len(new_rows)
        return {
            "succeeded": True,
            "target_table": target_table,
            "rows_inserted": rows_inserted,
        }
