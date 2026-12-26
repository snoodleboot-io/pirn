"""Unit tests for :class:`DowntimeEventClassifier`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.production.downtime_event_classifier import (
    DowntimeEventClassifier,
)

_SERIES_WITH_GAP: list[dict[str, Any]] = [
    {"timestamp_iso": "2026-01-01T00:00:00Z", "rate_bopd": 100.0},
    {"timestamp_iso": "2026-01-02T00:00:00Z", "rate_bopd": 0.0},
    {"timestamp_iso": "2026-01-03T00:00:00Z", "rate_bopd": 0.0},
    {"timestamp_iso": "2026-01-04T00:00:00Z", "rate_bopd": 80.0},
]
_SERIES_NO_GAP: list[dict[str, Any]] = [
    {"timestamp_iso": "2026-01-01T00:00:00Z", "rate_bopd": 100.0},
    {"timestamp_iso": "2026-01-02T00:00:00Z", "rate_bopd": 90.0},
]


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, gap_threshold_hours: float = 4.0) -> DowntimeEventClassifier:
        return DowntimeEventClassifier(
            production_series=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the production_series missing-input check
            gap_threshold_hours=gap_threshold_hours,
            _config=KnotConfig(id="dec", validate_io=False),
        )

    async def test_rejects_zero_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "gap_threshold_hours"):
            await knot.process(production_series=_SERIES_WITH_GAP, gap_threshold_hours=0.0)

    async def test_rejects_non_numeric_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "gap_threshold_hours"):
            await knot.process(production_series=_SERIES_WITH_GAP, gap_threshold_hours="4")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the production_series type guard

    async def test_rejects_missing_timestamp(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "timestamp_iso"):
            await knot.process(
                production_series=[{"rate_bopd": 0.0}],
                gap_threshold_hours=4.0,
            )

    async def test_rejects_missing_rate_bopd(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "rate_bopd"):
            await knot.process(
                production_series=[{"timestamp_iso": "2026-01-01T00:00:00Z"}],
                gap_threshold_hours=4.0,
            )

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot(gap_threshold_hours=4.0)
        with self.assertRaisesRegex(NotImplementedError, "DowntimeEventClassifier"):
            await knot.process(production_series=_SERIES_WITH_GAP, gap_threshold_hours=4.0)

    async def test_raises_not_implemented_for_series_without_gaps(self) -> None:
        knot = self._make_knot(gap_threshold_hours=4.0)
        with self.assertRaisesRegex(NotImplementedError, "DowntimeEventClassifier"):
            await knot.process(production_series=_SERIES_NO_GAP, gap_threshold_hours=4.0)
