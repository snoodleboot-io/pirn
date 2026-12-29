"""``DuplicateKeyGuard`` — refuse a batch that leaves a natural key on two rows.

A batched loader classifies rows in Python before writing them, but the database
decides what counts as the same key. Under a case-insensitive collation or a
type coercion, two values Python holds apart (``'abc'`` and ``'ABC'``) can be one
key to the database, and both would be inserted. The guard runs inside the
loader's transaction, after its inserts, so raising rolls the whole batch back.

Algorithm:
    1. Take the keys the batch inserted, dropping any holding ``None`` (a NULL
       key never matches another row). Updates cannot create a duplicate.
    2. Group the target's rows for those keys by the key columns, in chunks
       within the backend's bind-parameter limit, keeping groups of more than
       one row. The database applies its own equality to both the filter and the
       grouping.
    3. Raise ``ValueError`` naming the loader and a few offending keys if any
       group is found.

References:
    [1] SQLite collating sequences:
        https://www.sqlite.org/datatype3.html#collating_sequences
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.connectors.database_connection_pool import DatabaseConnectionPool

from pirn_data.specializations.key_filtered_fetch import KeyFilteredFetch


class DuplicateKeyGuard:
    """Raise when an inserted natural key is now held by more than one row."""

    @staticmethod
    async def check(
        transaction: DatabaseConnectionPool,
        knot_name: str,
        target_table: str,
        key_columns: tuple[str, ...],
        inserted_keys: Sequence[tuple[Any, ...]],
        extra_condition: str | None = None,
    ) -> None:
        """Verify each inserted key is on exactly one row of ``target_table``.

        Args:
            transaction: The open transaction that performed the inserts.
            knot_name: The loader's class name, used to prefix the error.
            target_table: The table the batch wrote to.
            key_columns: The natural-key column names, in key-tuple order.
            inserted_keys: Key tuples of the rows the batch inserted.
            extra_condition: Restricts which rows count, e.g. current rows only.

        Raises:
            ValueError: If any of those keys is on more than one row.
        """
        keys = [key for key in inserted_keys if None not in key]
        if not keys:
            return
        column_list = ", ".join(key_columns)
        duplicates = await KeyFilteredFetch.fetch_all(
            transaction,
            f"SELECT {column_list} FROM {target_table}",
            key_columns,
            keys,
            extra_condition=extra_condition,
            suffix=f" GROUP BY {column_list} HAVING COUNT(*) > 1",
        )
        if duplicates:
            offending = [tuple(row) for row in duplicates[:5]]
            raise ValueError(
                f"{knot_name}: the batch would leave more than one row in {target_table} "
                f"for natural key(s) {offending}: either the batch repeats a key, or the "
                "database treats values as equal that differ in the source (collation or "
                "type coercion); nothing was written"
            )
