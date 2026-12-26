"""Unit tests for :class:`DrillingParameters`."""

from __future__ import annotations

import unittest
from datetime import UTC, datetime

from pirn_oilgas.types.drilling_parameters import DrillingParameters


class TestConstruction(unittest.TestCase):
    def test_default_values(self) -> None:
        params = DrillingParameters()
        assert params.well_id == ""
        assert params.depth_count == 0
        assert isinstance(params.fetched_at, datetime)

    def test_full_values(self) -> None:
        when = datetime(2026, 1, 1, tzinfo=UTC)
        params = DrillingParameters(well_id="W", depth_count=4, fetched_at=when)
        assert params.well_id == "W"
        assert params.depth_count == 4
        assert params.fetched_at == when


class TestAuditDict(unittest.TestCase):
    def test_audit_dict_keys(self) -> None:
        when = datetime(2026, 1, 1, tzinfo=UTC)
        params = DrillingParameters(well_id="W", depth_count=2, fetched_at=when)
        d = params._pirn_audit_dict()
        assert d == {
            "well_id": "W",
            "depth_count": 2,
            "fetched_at": when.isoformat(),
        }


class TestFrozen(unittest.TestCase):
    def test_frozen_disallows_mutation(self) -> None:
        params = DrillingParameters(well_id="W")
        try:
            params.depth_count = 1  # pyright: ignore[reportAttributeAccessIssue]  # frozen model: assignment must raise
        except Exception:
            return
        raise AssertionError("DrillingParameters must be frozen")
