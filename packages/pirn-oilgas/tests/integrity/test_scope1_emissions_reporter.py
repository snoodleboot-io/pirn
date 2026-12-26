"""Unit tests for :class:`Scope1EmissionsReporter`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.integrity.scope1_emissions_reporter import (
    Scope1EmissionsReporter,
)

_EVENTS: list[dict[str, Any]] = [
    {"source_type": "flaring", "volume_mcf": 100.0, "gas_type": "ch4"},
    {"source_type": "venting", "volume_mcf": 50.0, "gas_type": "co2"},
]


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> Scope1EmissionsReporter:
        return Scope1EmissionsReporter(
            events=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the events missing-input check
            _config=KnotConfig(id="s1", validate_io=False),
        )

    async def test_rejects_non_dict_factors(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "co2_eq_factors"):
            await knot.process(events=_EVENTS, co2_eq_factors="not_a_dict")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the co2_eq_factors type guard

    async def test_returns_emissions_report(self) -> None:
        knot = self._make_knot()
        out = await knot.process(events=_EVENTS)
        assert out["event_count"] == 2
        assert isinstance(out["total_co2e_tonnes"], float)
        assert isinstance(out["sources"], list)

    async def test_empty_events(self) -> None:
        knot = self._make_knot()
        out = await knot.process(events=[])
        assert out["event_count"] == 0
        assert out["total_co2e_tonnes"] == 0.0

    async def test_tonnes_use_each_gases_own_density(self) -> None:
        knot = self._make_knot()
        per_mcf = {"ch4": 16.043, "co2": 44.010, "n2o": 44.013}
        gwp = {"ch4": 25.0, "co2": 1.0, "n2o": 298.0}
        for gas, molar_mass in per_mcf.items():
            out = await knot.process(
                events=[{"source_type": "flaring", "volume_mcf": 10.0, "gas_type": gas}]
            )
            tonnes_per_mcf = molar_mass * 1000.0 / 379.5 * 0.000453592
            assert abs(out["total_co2e_tonnes"] - 10.0 * gwp[gas] * tonnes_per_mcf) < 1e-9
        assert abs(16.043 * 1000.0 / 379.5 * 0.000453592 - 0.0192) < 1e-4
        assert abs(44.010 * 1000.0 / 379.5 * 0.000453592 - 0.0526) < 1e-4

    async def test_rejects_unknown_gas_type(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "unknown gas_type"):
            await knot.process(
                events=[{"source_type": "venting", "volume_mcf": 1.0, "gas_type": "h2s"}]
            )

    async def test_rejects_gas_without_factor(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "no CO2-equivalent factor"):
            await knot.process(
                events=[{"source_type": "venting", "volume_mcf": 1.0, "gas_type": "n2o"}],
                co2_eq_factors={"ch4": 25.0},
            )

    async def test_rejects_event_without_gas_type(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "gas_type"):
            await knot.process(events=[{"source_type": "venting", "volume_mcf": 1.0}])
