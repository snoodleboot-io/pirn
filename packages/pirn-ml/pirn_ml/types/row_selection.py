"""``RowSelection`` — an immutable, packed selection of source row positions.

A :class:`~pirn_ml.types.dataset_manifest.DatasetManifest` partition names the
source rows it covers. Holding those positions as a Python tuple costs about
36 bytes per row and makes every content hash walk the tuple element by
element. ``RowSelection`` stores them as little-endian packed ``int64`` bytes
(8 bytes per row) and identifies itself by ``{"count", "sha256"}``, so hashing
is one C-speed pass over the bytes and the audit view never carries positions.

An empty selection means "every row of the source", exactly as an empty tuple
did. Equality is structural (same positions in the same order).
"""

from __future__ import annotations

import hashlib
import sys
from array import array
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cached_property
from typing import Any, overload

from pirn.core.pirn_opaque_value import PirnOpaqueValue


@dataclass(frozen=True, eq=False)
class RowSelection(PirnOpaqueValue):
    """Packed, immutable row positions with a fixed-size identity."""

    packed: bytes = b""

    @classmethod
    def from_positions(cls, positions: Iterable[int]) -> RowSelection:
        """Pack ``positions`` (non-negative ints, kept in the given order)."""
        values = array("q", positions)
        if values and min(values) < 0:
            raise ValueError("RowSelection: positions must be non-negative")
        if sys.byteorder == "big":
            values.byteswap()
        return cls(packed=values.tobytes())

    def __post_init__(self) -> None:
        if len(self.packed) % 8 != 0:
            raise ValueError("RowSelection: packed must hold whole int64 values")

    @cached_property
    def _view(self) -> Any:
        if sys.byteorder == "little":
            return memoryview(self.packed).cast("q")
        values = array("q")
        values.frombytes(self.packed)
        values.byteswap()
        return values

    @cached_property
    def sha256(self) -> str:
        """Hex digest of the packed bytes."""
        return hashlib.sha256(self.packed).hexdigest()

    def __len__(self) -> int:
        return len(self.packed) // 8

    def __bool__(self) -> bool:
        return bool(self.packed)

    def __iter__(self) -> Iterator[int]:
        return iter(self._view)

    @overload
    def __getitem__(self, index: int) -> int: ...

    @overload
    def __getitem__(self, index: slice) -> tuple[int, ...]: ...

    def __getitem__(self, index: int | slice) -> int | tuple[int, ...]:
        if isinstance(index, slice):
            return tuple(self._view[index])
        return int(self._view[index])

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, RowSelection):
            return NotImplemented
        return self.packed == other.packed

    def __hash__(self) -> int:
        return hash(self.packed)

    def compose(self, positions: Iterable[int]) -> RowSelection:
        """Map ``positions`` (relative to this selection) back onto source rows.

        An empty selection covers the whole source, so positions are already
        source positions.
        """
        if not self:
            return RowSelection.from_positions(positions)
        view = self._view
        return RowSelection.from_positions(view[position] for position in positions)

    def identity(self) -> dict[str, Any]:
        """Fixed-size identity: the position count and the digest of the packed bytes."""
        return {"count": len(self), "sha256": self.sha256}

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return self.identity()

    def __pirn_canonical__(self) -> dict[str, Any]:
        """Identity is the count and the digest of the packed bytes, never the positions."""
        return {"__pirn_type__": "row_selection", "count": len(self), "sha256": self.sha256}
