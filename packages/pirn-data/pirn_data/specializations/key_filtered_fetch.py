"""``KeyFilteredFetch`` — read only the target rows whose key is in a batch.

The SCD merges used to ``SELECT`` the whole current target table and index it in
Python, which costs O(target rows) however small the batch is. This helper reads
only the rows whose natural key appears in the batch, in chunks small enough for
the tightest bind-parameter limit among the supported backends (SQLite's legacy
999), so the read is O(batch) when the key column is indexed.

Algorithm:
    1. Deduplicate the batch keys, keeping first-seen order.
    2. Split them into chunks of at most ``max_parameters`` bind values.
    3. For each chunk, append a key filter to the select: ``k IN (?, ...)`` for
       a single key column, an OR of ``(k1 = ? AND k2 = ?)`` terms for a
       composite key. A ``None`` key value is matched with ``IS NULL`` because
       ``= NULL`` never matches, which keeps results identical to the old
       whole-table read where Python compared ``None == None``.
    4. Concatenate the chunks' rows.

References:
    [1] SQLite limits — SQLITE_MAX_VARIABLE_NUMBER defaults to 999 before 3.32:
        https://www.sqlite.org/limits.html
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.connectors.database_connection_pool import DatabaseConnectionPool


class KeyFilteredFetch:
    """Fetch the rows of a table whose key columns match a set of keys."""

    @staticmethod
    def _key_condition(
        key_columns: tuple[str, ...], keys: Sequence[tuple[Any, ...]]
    ) -> tuple[str, list[Any]]:
        """Build the SQL condition and bind values matching any of ``keys``."""
        parameters: list[Any] = []
        if len(key_columns) == 1:
            column = key_columns[0]
            values = [key[0] for key in keys if key[0] is not None]
            terms: list[str] = []
            if values:
                terms.append(f"{column} IN ({', '.join(['?'] * len(values))})")
                parameters.extend(values)
            if len(values) != len(keys):
                terms.append(f"{column} IS NULL")
            return "(" + " OR ".join(terms) + ")", parameters
        clauses: list[str] = []
        for key in keys:
            parts: list[str] = []
            for column, value in zip(key_columns, key, strict=True):
                if value is None:
                    parts.append(f"{column} IS NULL")
                else:
                    parts.append(f"{column} = ?")
                    parameters.append(value)
            clauses.append("(" + " AND ".join(parts) + ")")
        return "(" + " OR ".join(clauses) + ")", parameters

    @staticmethod
    async def fetch_all(
        pool: DatabaseConnectionPool,
        select_sql: str,
        key_columns: tuple[str, ...],
        keys: Sequence[tuple[Any, ...]],
        extra_condition: str | None = None,
        max_parameters: int = 500,
    ) -> list[Any]:
        """Run ``select_sql`` once per chunk of ``keys`` and return all rows.

        Args:
            pool: Pool (or transaction) to read from.
            select_sql: ``SELECT ... FROM table`` with no WHERE clause.
            key_columns: The natural-key column names, in key-tuple order.
            keys: The batch's key tuples; duplicates are collapsed.
            extra_condition: Optional fixed condition ANDed with the key filter.
            max_parameters: Bind values per statement; stay under the backend limit.

        Returns:
            The matching rows, chunk by chunk.
        """
        unique_keys = list(dict.fromkeys(keys))
        chunk_size = max(1, max_parameters // len(key_columns))
        rows: list[Any] = []
        for start in range(0, len(unique_keys), chunk_size):
            condition, parameters = KeyFilteredFetch._key_condition(
                key_columns, unique_keys[start : start + chunk_size]
            )
            where = condition if extra_condition is None else f"{extra_condition} AND {condition}"
            rows.extend(await pool.fetch_all(f"{select_sql} WHERE {where}", parameters))
        return rows
