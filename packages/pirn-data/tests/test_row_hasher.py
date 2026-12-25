"""``RowHasher`` tells any two rows apart and refuses what it cannot encode (PIR-898)."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

import pytest
from pirn.core.content_hasher import ContentHasher
from pirn.exceptions.unhashable_value_error import UnhashableValueError

from pirn_data.row_hasher import RowHasher

_DISTINCT_ROWS: list[tuple[Any, ...]] = [
    (datetime(2020, 1, 1), "a"),
    (datetime(2021, 1, 1), "a"),
    (datetime(2020, 1, 1, tzinfo=UTC), "a"),
    (date(2020, 1, 1), "a"),
    ("2020-01-01T00:00:00", "a"),
    (time(12, 30), "a"),
    (timedelta(seconds=1), "a"),
    (1_000_000, "a"),
    (Decimal("1.5"), "a"),
    (Decimal("2.5"), "a"),
    ("1.5", "a"),
    (1.5, "a"),
    (uuid.UUID(int=1), "a"),
    (uuid.UUID(int=2), "a"),
    ([Decimal("1.5")], "a"),
    ({"amount": Decimal("1.5")}, "a"),
    ({"amount": Decimal("2.5")}, "a"),
    (["decimal", "1.5"], "a"),
    (None, "a"),
]


def test_rows_that_differ_only_in_a_driver_typed_value_hash_apart() -> None:
    # Arrange — a non-strict ContentHasher.hash gave every one of the rows
    # holding a datetime, date or Decimal the same "unhashable" sentinel.
    hashes = [RowHasher.hash(row) for row in _DISTINCT_ROWS]

    # Act / Assert
    assert len(set(hashes)) == len(_DISTINCT_ROWS)
    assert not any("unhashable" in value for value in hashes)


@pytest.mark.parametrize("row", _DISTINCT_ROWS)
def test_equal_rows_hash_alike(row: tuple[Any, ...]) -> None:
    # Arrange — rebuilt, so equality is by value and not by object.
    rebuilt = tuple(row)

    # Act / Assert
    assert RowHasher.hash(row) == RowHasher.hash(rebuilt)


def test_a_row_of_plain_values_keeps_its_content_hasher_hash() -> None:
    # Arrange — stored hashes of such rows must not change, or every row of an
    # existing table would be versioned again on the next run.
    row = (1, "alice", None, 2.5, True, b"raw")

    # Act / Assert
    assert RowHasher.hash(row) == ContentHasher.hash(row, strict=True)


def test_bytearray_and_memoryview_hash_like_their_bytes() -> None:
    # Arrange — drivers return either for a BLOB, next to a value needing the pair encoding.
    when = datetime(2020, 1, 1)

    # Act / Assert
    assert RowHasher.hash((when, bytearray(b"x"))) == RowHasher.hash((when, b"x"))
    assert RowHasher.hash((when, memoryview(b"x"))) == RowHasher.hash((when, b"x"))


def test_a_value_with_no_canonical_form_is_refused_not_collapsed() -> None:
    # Arrange
    row = (1, object())

    # Act / Assert
    with pytest.raises(UnhashableValueError):
        RowHasher.hash(row)
