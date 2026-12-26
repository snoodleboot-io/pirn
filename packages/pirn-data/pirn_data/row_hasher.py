"""``RowHasher`` — one content hash for a database row's values.

Change detection (``ScdType2`` in row-hash mode, ``ReconciliationDiff``)
compares a hash of a row's values.  The hash must tell any two different rows
apart, and must fail loudly on a value it cannot encode: a hash that quietly
collapses rows makes a changed row look unchanged, and the change is lost.

Algorithm:
    1. Unless the row holds a top-level ``datetime``, ``date``, ``time``,
       ``timedelta``, ``Decimal`` or ``UUID`` (which strict hashing always
       refuses, so step 2 is taken directly), hash the value tuple with
       ``ContentHasher.hash(values, strict=True)``.
       A row of ``None``, ``bool``, ``int``, ``float``, ``str`` and ``bytes``
       values is hashed this way, unchanged from earlier releases.
    2. If the tuple holds a value ``ContentHasher`` has no canonical form for,
       encode every value as a ``[tag, form]`` pair and hash the pairs under a
       versioned key.  Driver types get an exact text form: ``datetime``,
       ``date`` and ``time`` their ISO 8601 form, ``timedelta`` its whole
       microseconds, ``Decimal`` and ``UUID`` their ``str``.  Lists, tuples
       and string-keyed mappings (array and JSON columns) are encoded
       element by element.
    3. A value with neither form raises ``UnhashableValueError``.

    The pair encoding is hashed as a mapping and step 1 hashes a tuple, so a
    hash from one step never equals a hash from the other.

References:
    [1] pirn — ContentHasher: pirn/core/content_hasher.py
    [2] ISO 8601 date and time format: https://www.iso.org/iso-8601-date-and-time-format.html
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, ClassVar
from uuid import UUID

from pirn.core.content_hasher import ContentHasher
from pirn.core.shape_guard import ShapeGuard
from pirn.exceptions.unhashable_value_error import UnhashableValueError


class RowHasher:
    """Hashes a row's values so that different rows never share a hash."""

    #: The key the pair encoding is hashed under; bump it if the encoding changes.
    _encoding_key: ClassVar[str] = "pirn_data.row/v1"

    #: Exact types ``ContentHasher.hash(strict=True)`` is known to refuse, so a
    #: row holding one goes straight to the pair encoding instead of paying for
    #: a strict attempt that must fail. Subclasses and nested values still take
    #: the try-then-fall-back path, so no row changes hash.
    _always_encoded_types: ClassVar[frozenset[type]] = frozenset(
        {datetime, date, time, timedelta, Decimal, UUID}
    )

    @staticmethod
    def hash(values: tuple[Any, ...]) -> str:
        """Return a ``sha256:`` content hash of ``values``.

        Args:
            values: One row's values, in column order.

        Returns:
            ``"sha256:<hex>"``.  Equal tuples hash alike; different tuples
            hash apart.

        Raises:
            UnhashableValueError: If a value has no canonical form (see the
                module docstring for the supported types).
        """
        if any(type(value) in RowHasher._always_encoded_types for value in values):
            return RowHasher._hash_encoded(values)
        try:
            return ContentHasher.hash(values, strict=True)
        except UnhashableValueError:
            return RowHasher._hash_encoded(values)

    @staticmethod
    def _hash_encoded(values: tuple[Any, ...]) -> str:
        """Hash ``values`` as ``[tag, form]`` pairs under the versioned key."""
        encoded = [RowHasher._encode(value) for value in values]
        return ContentHasher.hash({RowHasher._encoding_key: encoded}, strict=True)

    @staticmethod
    def _encode(value: object) -> list[object]:
        """Encode one value as a ``[tag, form]`` pair; see the module docstring."""
        # ``datetime`` before ``date``: a datetime is a date.
        if isinstance(value, datetime):
            return ["datetime", value.isoformat()]
        if isinstance(value, date):
            return ["date", value.isoformat()]
        if isinstance(value, time):
            return ["time", value.isoformat()]
        if isinstance(value, timedelta):
            return ["timedelta", value // timedelta(microseconds=1)]
        if isinstance(value, Decimal):
            return ["decimal", str(value)]
        if isinstance(value, UUID):
            return ["uuid", str(value)]
        # A BLOB hashes as its bytes, whichever buffer type the driver returns.
        if isinstance(value, bytearray):
            return ["value", bytes(value)]
        if isinstance(value, memoryview):
            return ["value", value.tobytes()]
        if ShapeGuard.is_list_or_tuple(value):
            return ["list", [RowHasher._encode(item) for item in value]]
        if ShapeGuard.is_str_keyed_mapping(value):
            return ["map", {key: RowHasher._encode(item) for key, item in value.items()}]
        # Anything else is ContentHasher's to accept or refuse, strictly.
        return ["value", value]
