"""Unit tests for :class:`GasChromatographyAnalyzer`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.integrity.gas_chromatography_analyzer import (
    GasChromatographyAnalyzer,
)

_GC_REPORT: dict[str, Any] = {
    "components": [
        {"name": "methane", "area_percent": 90.0},
        {"name": "ethane", "area_percent": 10.0},
    ],
    "total_area": 100.0,
}


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, normalize: bool = True) -> GasChromatographyAnalyzer:
        return GasChromatographyAnalyzer(
            gc_report=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the gc_report missing-input check
            normalize_fractions=normalize,
            _config=KnotConfig(id="gc", validate_io=False),
        )

    async def test_rejects_non_bool_normalize(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "normalize_fractions"):
            await knot.process(gc_report=_GC_REPORT, normalize_fractions="yes")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the normalize_fractions type guard

    async def test_rejects_non_dict_report(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "gc_report"):
            await knot.process(gc_report=[], normalize_fractions=True)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the gc_report type guard

    async def test_rejects_missing_components(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "components"):
            await knot.process(gc_report={"total_area": 100.0}, normalize_fractions=True)

    async def test_rejects_missing_total_area(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "total_area"):
            await knot.process(
                gc_report={"components": [{"name": "methane", "area_percent": 90.0}]},
                normalize_fractions=True,
            )

    async def test_returns_mole_fractions(self) -> None:
        knot = self._make_knot()
        out = await knot.process(gc_report=_GC_REPORT, normalize_fractions=True)
        assert abs(out["mole_fractions"]["methane"] - 0.9) < 1e-9
        assert abs(out["mole_fractions"]["ethane"] - 0.1) < 1e-9

    async def test_heating_value_and_gravity_from_gpa_2145_properties(self) -> None:
        knot = self._make_knot()
        out = await knot.process(gc_report=_GC_REPORT, normalize_fractions=True)
        assert abs(out["gross_heating_value_btu_scf"] - (0.9 * 1010.0 + 0.1 * 1769.6)) < 1e-9
        assert abs(out["specific_gravity"] - (0.9 * 16.043 + 0.1 * 30.070) / 28.9625) < 1e-9

    async def test_inert_components_add_no_heating_value(self) -> None:
        knot = self._make_knot()
        report: dict[str, Any] = {
            "components": [
                {"name": "Methane", "area_percent": 50.0},
                {"name": "nitrogen", "area_percent": 50.0},
            ],
            "total_area": 100.0,
        }
        out = await knot.process(gc_report=report, normalize_fractions=True)
        assert abs(out["gross_heating_value_btu_scf"] - 505.0) < 1e-9

    async def test_unnormalised_fractions_keep_percent_scale(self) -> None:
        knot = self._make_knot()
        out = await knot.process(gc_report=_GC_REPORT, normalize_fractions=False)
        assert abs(out["mole_fractions"]["methane"] - 90.0) < 1e-9

    async def test_rejects_unknown_component(self) -> None:
        knot = self._make_knot()
        report: dict[str, Any] = {
            "components": [{"name": "unobtainium", "area_percent": 100.0}],
            "total_area": 100.0,
        }
        with self.assertRaisesRegex(ValueError, "unknown component"):
            await knot.process(gc_report=report, normalize_fractions=True)

    async def test_rejects_non_positive_total_area(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "total_area"):
            await knot.process(
                gc_report={"components": _GC_REPORT["components"], "total_area": 0.0},
                normalize_fractions=True,
            )

    async def test_rejects_empty_components(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "components"):
            await knot.process(
                gc_report={"components": [], "total_area": 100.0}, normalize_fractions=True
            )
