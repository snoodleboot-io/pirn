"""``DimTableLoad`` — full dimension table load with configurable SCD logic.

Orchestrates a full dimension load:

1. Fetch source rows.
2. Generate a surrogate key for each new row (auto-increment via
   ``MAX(surrogate_key_column) + 1`` on the target table).
3. Apply either Type 1 (overwrite) or Type 2 (history) SCD logic.

``scd_type`` accepts ``1`` or ``2`` (default ``1``).  For Type 2 the
target table must carry ``valid_from``, ``valid_to``, and ``is_current``
columns whose names are configurable via the corresponding parameters.

Algorithm:
    1. Receive resolved inputs in ``process()``.
    2. Validate all inputs: pool types, non-empty strings, identifier safety,
       and scd_type membership.
    3. Fetch all source rows and determine the next surrogate key from
       ``MAX(surrogate_key_column)`` on the target table.
    4. Fetch the existing target rows for the batch's natural keys once
       (chunked ``IN`` filters), classify every source row in Python, and
       assign surrogate keys in source order.
       - Type 1: INSERT new rows; UPDATE known rows.
       - Type 2: INSERT new rows with history columns; close out changed
         rows before inserting the new version.
    5. Apply one ``execute_many`` per statement kind inside one transaction,
       so a failure leaves the dimension untouched.
    6. Return a summary dict with ``succeeded``, ``target_table``,
       ``rows_inserted``, and ``rows_updated`` (Type 1) or ``rows_closed``
       (Type 2).

Before the transaction commits, ``DuplicateKeyGuard`` checks that no inserted
natural key is on more than one row (current rows for history tables) and
raises ``ValueError``, rolling the batch back, if one is.

References:
    [1] pirn — DatabaseConnectionPool interface:
        pirn/connectors/database_connection_pool.py
    [2] pirn — IdentifierValidator (SQL injection guard):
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


class DimTableLoad(Knot):
    """Full dimension load with surrogate key generation and configurable SCD logic."""

    def __init__(
        self,
        *,
        source_pool: Knot | DatabaseConnectionPool,
        source_query: Knot | str,
        target_pool: Knot | DatabaseConnectionPool,
        target_table: Knot | str,
        natural_key_columns: Knot | tuple[str, ...],
        non_key_columns: Knot | tuple[str, ...],
        surrogate_key_column: Knot | str,
        scd_type: Knot | int,
        valid_from_column: Knot | str,
        valid_to_column: Knot | str,
        current_flag_column: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            source_pool=source_pool,
            source_query=source_query,
            target_pool=target_pool,
            target_table=target_table,
            natural_key_columns=natural_key_columns,
            non_key_columns=non_key_columns,
            surrogate_key_column=surrogate_key_column,
            scd_type=scd_type,
            valid_from_column=valid_from_column,
            valid_to_column=valid_to_column,
            current_flag_column=current_flag_column,
            _config=_config,
            **kwargs,
        )

    @staticmethod
    def _max_sk_query(target_table: str, surrogate_key_column: str) -> str:
        return f"SELECT COALESCE(MAX({surrogate_key_column}), 0) FROM {target_table}"

    @staticmethod
    def _insert_type1_query(
        target_table: str,
        surrogate_key_column: str,
        natural_key_columns: tuple[str, ...],
        non_key_columns: tuple[str, ...],
    ) -> str:
        all_cols = [surrogate_key_column, *natural_key_columns, *non_key_columns]
        col_list = ", ".join(all_cols)
        placeholders = ", ".join(["?"] * len(all_cols))
        return f"INSERT INTO {target_table} ({col_list}) VALUES ({placeholders})"

    @staticmethod
    def _update_type1_query(
        target_table: str,
        natural_key_columns: tuple[str, ...],
        non_key_columns: tuple[str, ...],
    ) -> str:
        set_clause = ", ".join(f"{c} = ?" for c in non_key_columns)
        where = " AND ".join(f"{c} = ?" for c in natural_key_columns)
        return f"UPDATE {target_table} SET {set_clause} WHERE {where}"

    @staticmethod
    def _close_out_query(
        target_table: str,
        natural_key_columns: tuple[str, ...],
        valid_to_column: str,
        current_flag_column: str,
    ) -> str:
        where = " AND ".join(f"{c} = ?" for c in natural_key_columns)
        return (
            f"UPDATE {target_table} "
            f"SET {valid_to_column} = ?, {current_flag_column} = 0 "
            f"WHERE {where} AND {current_flag_column} = 1"
        )

    @staticmethod
    def _insert_type2_query(
        target_table: str,
        surrogate_key_column: str,
        natural_key_columns: tuple[str, ...],
        non_key_columns: tuple[str, ...],
        valid_from_column: str,
        valid_to_column: str,
        current_flag_column: str,
    ) -> str:
        all_cols = [
            surrogate_key_column,
            *natural_key_columns,
            *non_key_columns,
            valid_from_column,
            valid_to_column,
            current_flag_column,
        ]
        col_list = ", ".join(all_cols)
        placeholders = ", ".join(["?"] * len(all_cols))
        return f"INSERT INTO {target_table} ({col_list}) VALUES ({placeholders})"

    @staticmethod
    async def _load_type1(
        batch: list[tuple[tuple[Any, ...], tuple[Any, ...]]],
        target_pool: DatabaseConnectionPool,
        target_table: str,
        surrogate_key_column: str,
        nk_tuple: tuple[str, ...],
        non_key_tuple: tuple[str, ...],
        next_sk: int,
    ) -> dict[str, int]:
        """Insert new keys and overwrite known ones: two statements, one transaction.

        The batch is read in source order, so a natural key repeated in the
        batch is inserted by its first row and updated by each later one, exactly
        as a row-at-a-time load does. A key holding NULL never matches a stored
        row (``= NULL`` is never true), so each such row is inserted.
        """
        select_q = f"SELECT {', '.join(nk_tuple)} FROM {target_table}"
        existing = await KeyFilteredFetch.fetch_by_key(
            target_pool,
            select_q,
            nk_tuple,
            [nk for nk, _ in batch if None not in nk],
        )
        known = set(existing)
        inserts: list[tuple[Any, ...]] = []
        updates: list[tuple[Any, ...]] = []
        for nk_values, non_key_values in batch:
            if None in nk_values or nk_values not in known:
                inserts.append((next_sk, *nk_values, *non_key_values))
                next_sk += 1
                if None not in nk_values:
                    known.add(nk_values)
            else:
                updates.append((*non_key_values, *nk_values))
        async with target_pool.transaction() as transaction:
            if inserts:
                await transaction.execute_many(
                    DimTableLoad._insert_type1_query(
                        target_table, surrogate_key_column, nk_tuple, non_key_tuple
                    ),
                    inserts,
                )
            if updates:
                await transaction.execute_many(
                    DimTableLoad._update_type1_query(target_table, nk_tuple, non_key_tuple),
                    updates,
                )
            await DuplicateKeyGuard.check(
                transaction,
                "DimTableLoad",
                target_table,
                nk_tuple,
                [row[1 : 1 + len(nk_tuple)] for row in inserts],
            )
        return {"rows_inserted": len(inserts), "rows_updated": len(updates)}

    @staticmethod
    async def _load_type2(
        batch: list[tuple[tuple[Any, ...], tuple[Any, ...]]],
        target_pool: DatabaseConnectionPool,
        target_table: str,
        surrogate_key_column: str,
        nk_tuple: tuple[str, ...],
        non_key_tuple: tuple[str, ...],
        history_columns: tuple[str, str, str],
        next_sk: int,
    ) -> dict[str, int]:
        """Version changed keys and insert new ones: two statements, one transaction.

        A natural key repeated in the batch supersedes its own earlier row: that
        row is inserted already closed, with the later row's timestamp, which is
        the state a row-at-a-time load leaves behind. A key holding NULL never
        matches a stored row, so each such row is inserted.
        """
        valid_from_column, valid_to_column, current_flag_column = history_columns
        select_q = f"SELECT {', '.join((*nk_tuple, *non_key_tuple))} FROM {target_table}"
        stored = await KeyFilteredFetch.fetch_by_key(
            target_pool,
            select_q,
            nk_tuple,
            [nk for nk, _ in batch if None not in nk],
            extra_condition=f"{current_flag_column} = 1",
        )
        key_width = len(nk_tuple)
        value_end = 1 + key_width + len(non_key_tuple)
        pending: dict[tuple[Any, ...], list[Any]] = {}
        inserts: list[list[Any]] = []
        closes: list[tuple[Any, ...]] = []
        rows_closed = 0
        for nk_values, non_key_values in batch:
            now_iso = datetime.now(UTC).isoformat()
            tracked = None not in nk_values
            if tracked and nk_values in pending:
                earlier = pending[nk_values]
                if tuple(earlier[1 + key_width : value_end]) == non_key_values:
                    continue
                earlier[value_end + 1] = now_iso
                earlier[value_end + 2] = 0
                rows_closed += 1
            elif tracked and nk_values in stored:
                if stored[nk_values] == non_key_values:
                    continue
                closes.append((now_iso, *nk_values))
                rows_closed += 1
            new_row = [next_sk, *nk_values, *non_key_values, now_iso, None, 1]
            next_sk += 1
            inserts.append(new_row)
            if tracked:
                pending[nk_values] = new_row
        async with target_pool.transaction() as transaction:
            if closes:
                await transaction.execute_many(
                    DimTableLoad._close_out_query(
                        target_table, nk_tuple, valid_to_column, current_flag_column
                    ),
                    closes,
                )
            if inserts:
                await transaction.execute_many(
                    DimTableLoad._insert_type2_query(
                        target_table,
                        surrogate_key_column,
                        nk_tuple,
                        non_key_tuple,
                        valid_from_column,
                        valid_to_column,
                        current_flag_column,
                    ),
                    [tuple(row) for row in inserts],
                )
            await DuplicateKeyGuard.check(
                transaction,
                "DimTableLoad",
                target_table,
                nk_tuple,
                [tuple(row[1 : 1 + key_width]) for row in inserts],
                extra_condition=f"{current_flag_column} = 1",
            )
        return {"rows_inserted": len(inserts), "rows_closed": rows_closed}

    async def process(
        self,
        *,
        source_pool: Any,
        source_query: Any,
        target_pool: Any,
        target_table: Any,
        natural_key_columns: Any,
        non_key_columns: Any,
        surrogate_key_column: Any,
        scd_type: Any,
        valid_from_column: Any,
        valid_to_column: Any,
        current_flag_column: Any,
        **_: Any,
    ) -> dict[str, Any]:
        PoolValidator.validate_pools(
            "DimTableLoad",
            source_pool=source_pool,
            target_pool=target_pool,
        )
        if not isinstance(source_query, str) or not source_query:
            raise ValueError("DimTableLoad: source_query must be a non-empty string")
        if not isinstance(target_table, str) or not target_table:
            raise ValueError("DimTableLoad: target_table must be a non-empty string")
        if scd_type not in (1, 2):
            raise ValueError("DimTableLoad: scd_type must be 1 or 2")
        IdentifierValidator.validate_column("target_table", target_table)
        IdentifierValidator.validate_column("surrogate_key_column", surrogate_key_column)
        nk_tuple = tuple(natural_key_columns)
        non_key_tuple = tuple(non_key_columns)
        IdentifierValidator.validate_columns("natural_key_columns", nk_tuple)
        IdentifierValidator.validate_columns("non_key_columns", non_key_tuple)
        if scd_type == 2:
            for col_name, col_val in (
                ("valid_from_column", valid_from_column),
                ("valid_to_column", valid_to_column),
                ("current_flag_column", current_flag_column),
            ):
                IdentifierValidator.validate_column(col_name, col_val)
        source_columns = (*nk_tuple, *non_key_tuple)
        source_rows = await source_pool.fetch_all(source_query)
        sk_rows = await target_pool.fetch_all(
            self._max_sk_query(target_table, surrogate_key_column)
        )
        next_sk = sk_rows[0][0] + 1
        batch: list[tuple[tuple[Any, ...], tuple[Any, ...]]] = []
        for row in source_rows:
            row_dict = dict(zip(source_columns, row, strict=False))
            batch.append(
                (
                    tuple(row_dict[k] for k in nk_tuple),
                    tuple(row_dict[k] for k in non_key_tuple),
                )
            )
        if scd_type == 1:
            counts = await DimTableLoad._load_type1(
                batch,
                target_pool,
                target_table,
                surrogate_key_column,
                nk_tuple,
                non_key_tuple,
                next_sk,
            )
        else:
            counts = await DimTableLoad._load_type2(
                batch,
                target_pool,
                target_table,
                surrogate_key_column,
                nk_tuple,
                non_key_tuple,
                (valid_from_column, valid_to_column, current_flag_column),
                next_sk,
            )
        rows_inserted = counts["rows_inserted"]
        rows_updated = counts.get("rows_updated", 0)
        rows_closed = counts.get("rows_closed", 0)
        result: dict[str, Any] = {
            "succeeded": True,
            "target_table": target_table,
            "rows_inserted": rows_inserted,
        }
        if scd_type == 1:
            result["rows_updated"] = rows_updated
        else:
            result["rows_closed"] = rows_closed
        return result
