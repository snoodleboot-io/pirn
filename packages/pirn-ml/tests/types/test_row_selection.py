"""Tests for :class:`RowSelection`."""

from __future__ import annotations

import json
import unittest
from datetime import UTC, datetime

from pirn.core.content_hasher import ContentHasher

from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.row_selection import RowSelection


class TestRowSelection(unittest.TestCase):
    def test_round_trips_positions_in_order(self) -> None:
        selection = RowSelection.from_positions([5, 0, 9, 2**40])
        assert len(selection) == 4
        assert list(selection) == [5, 0, 9, 2**40]
        assert selection[2] == 9
        assert selection[-1] == 2**40
        assert selection[1:3] == (0, 9)
        assert len(selection.packed) == 32

    def test_empty_selection_is_falsy_and_means_all_rows(self) -> None:
        assert not RowSelection()
        assert len(RowSelection()) == 0
        assert RowSelection() == RowSelection.from_positions(())

    def test_equality_is_structural_and_order_sensitive(self) -> None:
        assert RowSelection.from_positions([1, 2]) == RowSelection.from_positions((1, 2))
        assert RowSelection.from_positions([1, 2]) != RowSelection.from_positions([2, 1])
        assert hash(RowSelection.from_positions([1, 2])) == hash(
            RowSelection.from_positions([1, 2])
        )

    def test_rejects_negative_positions_and_ragged_bytes(self) -> None:
        with self.assertRaises(ValueError):
            RowSelection.from_positions([1, -1])
        with self.assertRaises(ValueError):
            RowSelection(packed=b"123")

    def test_compose_maps_positions_through_the_selection(self) -> None:
        base = RowSelection.from_positions([10, 20, 30, 40])
        assert list(base.compose([3, 0])) == [40, 10]
        assert list(RowSelection().compose([3, 0])) == [3, 0]

    def test_canonical_identity_is_stable_and_differs_on_one_position(self) -> None:
        first = RowSelection.from_positions(range(1000))
        again = RowSelection.from_positions(range(1000))
        changed = RowSelection.from_positions([*range(999), 1001])
        assert first.__pirn_canonical__() == again.__pirn_canonical__()
        assert first.__pirn_canonical__() != changed.__pirn_canonical__()
        assert set(first.__pirn_canonical__()) == {"__pirn_type__", "count", "sha256"}
        assert first.__pirn_canonical__()["count"] == 1000
        assert ContentHasher.hash(first) == ContentHasher.hash(again)
        assert ContentHasher.hash(first) != ContentHasher.hash(changed)

    def test_manifest_audit_view_carries_count_and_digest_not_positions(self) -> None:
        fetched_at = datetime(2026, 1, 1, tzinfo=UTC)
        manifest = DatasetManifest(
            name="d:train",
            row_count=5000,
            fetched_at=fetched_at,
            row_indices=RowSelection.from_positions(range(5000)),
        )
        audit = manifest._pirn_audit_dict()
        assert audit["row_indices"] == {
            "count": 5000,
            "sha256": RowSelection.from_positions(range(5000)).sha256,
        }
        assert len(json.dumps(audit)) < 600

    def test_manifest_hash_differs_when_one_position_differs(self) -> None:
        fetched_at = datetime(2026, 1, 1, tzinfo=UTC)
        first = DatasetManifest(
            name="d",
            row_count=3,
            fetched_at=fetched_at,
            row_indices=RowSelection.from_positions([0, 1, 2]),
        )
        second = DatasetManifest(
            name="d",
            row_count=3,
            fetched_at=fetched_at,
            row_indices=RowSelection.from_positions([0, 1, 3]),
        )
        assert ContentHasher.hash(first) != ContentHasher.hash(second)
