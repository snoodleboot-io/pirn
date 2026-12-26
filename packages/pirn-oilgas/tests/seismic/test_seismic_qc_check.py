"""Unit tests for :class:`SeismicQCCheck`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.seismic_qc_check import SeismicQCCheck

_PASSING: dict[str, Any] = {"traces": [{"samples": [1.0]}] * 10, "fold": 20}
_LOW_FOLD: dict[str, Any] = {"traces": [], "fold": 5}


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> SeismicQCCheck:
        return SeismicQCCheck(
            data=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the data missing-input check
            max_null_pct=10.0,
            min_fold=10,
            max_amplitude=10000.0,
            _config=KnotConfig(id="qc", validate_io=False),
        )

    async def test_rejects_out_of_range_null_pct(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "max_null_pct"):
            await knot.process(
                data=_PASSING,
                max_null_pct=110.0,
                min_fold=10,
                max_amplitude=10000.0,
            )

    async def test_passes_valid_data(self) -> None:
        knot = self._make_knot()
        out = await knot.process(
            data=_PASSING,
            max_null_pct=10.0,
            min_fold=10,
            max_amplitude=10000.0,
        )
        assert out["passed"] is True
        assert out["trace_count"] == 10

    async def test_raises_on_low_fold(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(ValueError):
            await knot.process(
                data=_LOW_FOLD,
                max_null_pct=10.0,
                min_fold=10,
                max_amplitude=10000.0,
            )

    async def test_raises_when_amplitude_exceeds_maximum(self) -> None:
        knot = self._make_knot()
        data: dict[str, Any] = {"traces": [{"samples": [1.0, -20000.0]}] * 10, "fold": 20}
        with self.assertRaisesRegex(ValueError, "amplitude"):
            await knot.process(data=data, max_null_pct=10.0, min_fold=10, max_amplitude=10000.0)

    async def test_amplitude_at_maximum_passes_and_nulls_are_skipped(self) -> None:
        knot = self._make_knot()
        data: dict[str, Any] = {
            "traces": [None, {"samples": [1.0, -10000.0]}, [3.0, 4.0]],
            "fold": 20,
        }
        out = await knot.process(data=data, max_null_pct=50.0, min_fold=10, max_amplitude=10000.0)
        assert out["passed"] is True
        assert out["trace_count"] == 3

    async def test_rejects_malformed_trace(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "trace 0"):
            await knot.process(
                data={"traces": ["bad"], "fold": 20},
                max_null_pct=10.0,
                min_fold=10,
                max_amplitude=10000.0,
            )
