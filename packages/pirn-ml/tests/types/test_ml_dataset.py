"""Tests for :class:`DatasetManifest`."""

from __future__ import annotations

import hashlib
import unittest
from datetime import UTC, datetime

from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.row_selection import RowSelection


class TestMLDataset(unittest.TestCase):
    def test_construction_and_audit_dict(self) -> None:
        fetched_at = datetime(2026, 4, 29, 12, 0, tzinfo=UTC)
        dataset = DatasetManifest(
            name="customers",
            feature_names=("age", "income"),
            target_name="churned",
            row_count=1000,
            source_uri="db://prod/customers",
            fetched_at=fetched_at,
        )
        audit = dataset._pirn_audit_dict()
        assert audit == {
            "name": "customers",
            "feature_names": ["age", "income"],
            "target_name": "churned",
            "row_count": 1000,
            "source_uri": "db://prod/customers",
            "fetched_at": fetched_at.isoformat(),
            "row_indices": {"count": 0, "sha256": hashlib.sha256(b"").hexdigest()},
        }

    def test_row_indices_are_part_of_the_audit_identity(self) -> None:
        fetched_at = datetime(2026, 4, 29, 12, 0, tzinfo=UTC)
        first = DatasetManifest(
            name="d:fold0:test",
            row_count=2,
            fetched_at=fetched_at,
            row_indices=RowSelection.from_positions((0, 3)),
        )
        second = DatasetManifest(
            name="d:fold0:test",
            row_count=2,
            fetched_at=fetched_at,
            row_indices=RowSelection.from_positions((1, 2)),
        )
        audit = first._pirn_audit_dict()["row_indices"]
        assert audit == RowSelection.from_positions((0, 3)).identity()
        assert audit["count"] == 2
        assert first._pirn_audit_dict() != second._pirn_audit_dict()
