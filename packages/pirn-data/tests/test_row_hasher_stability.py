"""``RowHasher`` hashes are byte-identical to earlier releases and skip the doomed strict attempt."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any
from unittest.mock import patch

import pytest
from pirn.core.content_hasher import ContentHasher

from pirn_data.row_hasher import RowHasher

# Hashes produced by the release before the type pre-check. Stored hashes of
# existing tables are compared against these values, so none may ever change.
_PINNED: dict[str, tuple[tuple[Any, ...], str]] = {
    "plain": (
        (1, "alice", None, 2.5, True, b"raw"),
        "sha256:2940f5b35c1152defec7b47e9c618c2a6675198696842ac1e3f578ad0dec2a03",
    ),
    "datetime": (
        (1, datetime(2020, 1, 2, 3, 4, 5, 6), "a"),
        "sha256:ee4b25a579cc86ab8832cd83bba06feed33ed2699950d1f068e55671999ce2a4",
    ),
    "datetime_tz": (
        (datetime(2020, 1, 2, tzinfo=UTC),),
        "sha256:3b98be5aa6c2d1f51ce5e3b664b6bf62f92f4de1d50faa098be6c5d4de28aa7f",
    ),
    "date": (
        (date(2020, 1, 2), None),
        "sha256:999e95973d560d768a9ff573d8f1b19bec609706f923bdfdd373d3842d1ca00c",
    ),
    "time": (
        (time(12, 30, 1), 5),
        "sha256:2a57d41c45a39bb64c3a7a0c4be1c9fc10797a8e56f20dad502d508bf906e34e",
    ),
    "timedelta": (
        (timedelta(days=1, microseconds=7), "x"),
        "sha256:58eea7805fbbc31aad97972ff5415848a16c1955fed8363d7340c7fc89dff088",
    ),
    "decimal": (
        (Decimal("1.50"), 2),
        "sha256:35ec7ad833e59de11eef6d763c62850399687775a4fc72b1d1b9e634626bce2c",
    ),
    "uuid": (
        (uuid.UUID(int=12345), "u"),
        "sha256:b97eaa44b7abb3d83859290a8d9c6f89a1224da6023633babc1cd0156b1ca8b3",
    ),
    "mixed": (
        (1, datetime(2020, 1, 1), Decimal("2.5"), b"b", None, 1.5),
        "sha256:aa5329837d020044c10d50482b836cfd44f000adcf3942b452aa1ec43153b533",
    ),
    "nested_special": (
        ([Decimal("1.5"), 2], {"k": date(2020, 1, 1)}),
        "sha256:c871a9495200a693a3485a6f2c86003a69afb49bedb7bbf4ef4dfe8e27ffdb0a",
    ),
    "nested_plain": (
        ([1, 2], {"k": "v"}, (3, 4)),
        "sha256:744a931ff5377ec13b94c175085d3c8b137e89935003218934074191c86abef2",
    ),
    "bytearray_with_datetime": (
        (datetime(2020, 1, 1), bytearray(b"x")),
        "sha256:aebe19d4f1e783a0c5f0277fcc91237c78b486a422c40655ecfb7006b4812a94",
    ),
    "empty": (
        (),
        "sha256:5f3a40a2517a4e5f4658888c0a2839e5f60cbd0f8f4b654d6863d21ffbc01c73",
    ),
}


@pytest.mark.parametrize("name", sorted(_PINNED))
def test_hash_is_byte_identical_to_the_earlier_release(name: str) -> None:
    row, expected = _PINNED[name]

    assert RowHasher.hash(row) == expected


@pytest.mark.parametrize(
    "row",
    [
        (datetime(2020, 1, 1), 1),
        (1, date(2020, 1, 1)),
        (time(1), 1),
        (timedelta(1), 1),
        (Decimal("1"), 1),
        (uuid.UUID(int=1), 1),
    ],
)
def test_a_row_holding_a_special_type_makes_no_strict_attempt(row: tuple[Any, ...]) -> None:
    with patch.object(ContentHasher, "hash", wraps=ContentHasher.hash) as spy:
        RowHasher.hash(row)

    assert spy.call_count == 1
    assert not isinstance(spy.call_args.args[0], tuple)


def test_a_row_of_plain_values_makes_one_strict_attempt() -> None:
    with patch.object(ContentHasher, "hash", wraps=ContentHasher.hash) as spy:
        RowHasher.hash((1, "a", None, 2.5))

    assert spy.call_count == 1


def test_a_subclass_of_a_special_type_still_falls_back() -> None:
    class _Stamp(datetime):
        pass

    row = (_Stamp(2020, 1, 1),)

    assert RowHasher.hash(row) == RowHasher.hash((datetime(2020, 1, 1),))
