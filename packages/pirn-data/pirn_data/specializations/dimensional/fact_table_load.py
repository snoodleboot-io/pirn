"""``FactTableLoad`` — load fact rows with surrogate key resolution.

Resolves foreign-key surrogate keys for each incoming fact row by
looking up each dimension table.  When a natural key cannot be matched
in a dimension table, an "unknown" placeholder record is used
(late-arriving dimension handling).

Algorithm:
    1. Receive resolved ``source_pool``, ``source_query``, ``target_pool``,
       ``target_table``, ``source_columns``, ``fact_columns``,
       ``dim_lookups``, and ``unknown_sk`` in ``process()``.
    2. Validate all inputs: pool types, non-empty strings, identifier safety,
       and dim_lookups structure.
    3. Fetch all source rows.
    4. For each dimension, read the natural-key to surrogate-key map once for
       the keys the batch uses (chunked ``IN`` filters), then resolve every
       row from that map; substitute ``unknown_sk`` when no match is found.
       Matching is by Python value equality on the keys the dimension returns.
    5. INSERT every fact row (fact columns + resolved FKs) with one
       ``execute_many`` inside one transaction on the target pool.
    6. Return a summary dict with ``succeeded``, ``target_table``,
       ``rows_inserted``, and ``late_arriving_count``.

References:
    [1] pirn — DatabaseConnectionPool interface:
        pirn/connectors/database_connection_pool.py
    [2] pirn — IdentifierValidator (SQL injection guard):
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
from pirn_data.value_shape import ValueShape


class FactTableLoad(Knot):
    """Load fact rows with surrogate-key lookup and late-arriving dimension handling."""

    def __init__(
        self,
        *,
        source_pool: Knot | DatabaseConnectionPool,
        source_query: Knot | str,
        target_pool: Knot | DatabaseConnectionPool,
        target_table: Knot | str,
        source_columns: Knot | tuple[str, ...],
        fact_columns: Knot | tuple[str, ...],
        dim_lookups: Knot | Any,
        unknown_sk: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            source_pool=source_pool,
            source_query=source_query,
            target_pool=target_pool,
            target_table=target_table,
            source_columns=source_columns,
            fact_columns=fact_columns,
            dim_lookups=dim_lookups,
            unknown_sk=unknown_sk,
            _config=_config,
            **kwargs,
        )

    @staticmethod
    async def _load_surrogate_map(
        spec: dict[str, Any],
        row_dicts: list[dict[str, Any]],
        target_pool: DatabaseConnectionPool,
    ) -> dict[tuple[Any, ...], Any]:
        """Read one dimension's natural-key to surrogate-key map for the batch, once.

        Only the natural keys the batch uses are read (chunked ``IN`` filters).
        A natural key holding NULL is never looked up (``= NULL`` matches
        nothing), so it resolves to the unknown key. When a natural key has
        several dimension rows, the first one returned wins.
        """
        nk_cols = spec["natural_key_columns"]
        keys = [tuple(row[c] for c in nk_cols) for row in row_dicts]
        pool = spec["dim_pool"] or target_pool
        select_q = (
            f"SELECT {', '.join(nk_cols)}, {spec['surrogate_key_column']} FROM {spec['dim_table']}"
        )
        is_current = spec.get("is_current_column")
        rows = await KeyFilteredFetch.fetch_all(
            pool,
            select_q,
            nk_cols,
            [key for key in keys if None not in key],
            extra_condition=f"{is_current} = 1" if is_current else None,
        )
        surrogate_map: dict[tuple[Any, ...], Any] = {}
        for row in rows:
            row_t = tuple(row)
            surrogate_map.setdefault(row_t[: len(nk_cols)], row_t[len(nk_cols)])
        return surrogate_map

    @staticmethod
    def _build_insert_query(
        target_table: str,
        fact_columns: tuple[str, ...],
        fk_columns: list[str],
    ) -> str:
        all_cols = [*fact_columns, *fk_columns]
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
        source_columns: Any,
        fact_columns: Any,
        dim_lookups: Any,
        unknown_sk: Any,
        **_: Any,
    ) -> dict[str, Any]:
        PoolValidator.validate_pools(
            "FactTableLoad",
            source_pool=source_pool,
            target_pool=target_pool,
        )
        if not isinstance(source_query, str) or not source_query:
            raise ValueError("FactTableLoad: source_query must be a non-empty string")
        if not isinstance(target_table, str) or not target_table:
            raise ValueError("FactTableLoad: target_table must be a non-empty string")
        IdentifierValidator.validate_column("target_table", target_table)
        src_col_tuple = tuple(source_columns)
        fact_col_tuple = tuple(fact_columns)
        IdentifierValidator.validate_columns("source_columns", src_col_tuple)
        IdentifierValidator.validate_columns("fact_columns", fact_col_tuple)
        if not ValueShape.is_list_or_tuple(dim_lookups) or not dim_lookups:
            raise ValueError("FactTableLoad: dim_lookups must be a non-empty sequence")
        validated_lookups: list[dict[str, Any]] = []
        for idx, spec in enumerate(dim_lookups):
            label = f"dim_lookups[{idx}]"
            if not ValueShape.is_str_mapping(spec):
                raise TypeError(f"FactTableLoad: {label} must be a dict")
            _required_keys = (
                "dim_table",
                "natural_key_columns",
                "surrogate_key_column",
                "fact_fk_column",
            )
            for key in _required_keys:
                if key not in spec:
                    raise ValueError(f"FactTableLoad: {label} missing key {key!r}")
            IdentifierValidator.validate_column(f"{label}.dim_table", spec["dim_table"])
            IdentifierValidator.validate_column(
                f"{label}.surrogate_key_column", spec["surrogate_key_column"]
            )
            IdentifierValidator.validate_column(f"{label}.fact_fk_column", spec["fact_fk_column"])
            nk_cols = tuple(spec["natural_key_columns"])
            IdentifierValidator.validate_columns(f"{label}.natural_key_columns", nk_cols)
            if "is_current_column" in spec and spec["is_current_column"] is not None:
                IdentifierValidator.validate_column(
                    f"{label}.is_current_column", spec["is_current_column"]
                )
            dim_pool = spec.get("dim_pool", None)
            PoolValidator.validate_optional_pools(f"FactTableLoad: {label}", dim_pool=dim_pool)
            validated_lookups.append(
                {
                    "dim_table": spec["dim_table"],
                    "natural_key_columns": nk_cols,
                    "surrogate_key_column": spec["surrogate_key_column"],
                    "fact_fk_column": spec["fact_fk_column"],
                    "is_current_column": spec.get("is_current_column"),
                    "dim_pool": dim_pool,
                }
            )
        fk_columns = [spec["fact_fk_column"] for spec in validated_lookups]
        insert_q = self._build_insert_query(target_table, fact_col_tuple, fk_columns)
        source_rows = await source_pool.fetch_all(source_query)
        row_dicts = [dict(zip(src_col_tuple, row, strict=False)) for row in source_rows]
        surrogate_maps = [
            await self._load_surrogate_map(spec, row_dicts, target_pool)
            for spec in validated_lookups
        ]
        late_arriving_count = 0
        fact_rows: list[tuple[Any, ...]] = []
        for row_dict in row_dicts:
            fact_values = tuple(row_dict[c] for c in fact_col_tuple)
            fk_values: list[Any] = []
            for spec, surrogate_map in zip(validated_lookups, surrogate_maps, strict=True):
                nk_values = tuple(row_dict[c] for c in spec["natural_key_columns"])
                if nk_values in surrogate_map:
                    fk_values.append(surrogate_map[nk_values])
                else:
                    fk_values.append(unknown_sk)
                    late_arriving_count += 1
            fact_rows.append((*fact_values, *fk_values))
        if fact_rows:
            async with target_pool.transaction() as transaction:
                await transaction.execute_many(insert_q, fact_rows)
        rows_inserted = len(fact_rows)
        return {
            "succeeded": True,
            "target_table": target_table,
            "rows_inserted": rows_inserted,
            "late_arriving_count": late_arriving_count,
        }
