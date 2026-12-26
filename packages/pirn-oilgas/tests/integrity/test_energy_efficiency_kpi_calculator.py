"""Unit tests for :class:`EnergyEfficiencyKpiCalculator`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.integrity.energy_efficiency_kpi_calculator import (
    EnergyEfficiencyKpiCalculator,
)
from pirn_oilgas.types.scada_payload import ScadaPayload
from pirn_oilgas.types.scada_time_series import ScadaTimeSeries

_SERIES = ScadaPayload(
    metadata=ScadaTimeSeries(sensor_id="s", sample_count=10, sample_interval_sec=3600.0),
    data=np.full(10, 100.0),
)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> EnergyEfficiencyKpiCalculator:
        return EnergyEfficiencyKpiCalculator(
            energy_consumption=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the energy_consumption missing-input check
            production=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the production missing-input check
            baseline_kwh_per_boe=25.0,
            _config=KnotConfig(id="ek", validate_io=False),
        )

    async def test_returns_kpi_dict(self) -> None:
        knot = self._make_knot()
        out = await knot.process(
            energy_consumption=_SERIES, production=_SERIES, baseline_kwh_per_boe=25.0
        )
        # energy: 10 samples x 100 kW x 1 h = 1000 kWh; production: 10 x 100 bbl/d x (1/24) d
        expected = 1000.0 / (10 * 100.0 / 24.0)
        assert abs(out["kwh_per_boe"] - expected) < 1e-9
        assert abs(out["energy_intensity_index"] - expected / 25.0) < 1e-9

    async def test_rejects_non_positive_baseline(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "baseline_kwh_per_boe"):
            await knot.process(
                energy_consumption=_SERIES, production=_SERIES, baseline_kwh_per_boe=0.0
            )

    async def test_rejects_zero_production(self) -> None:
        knot = self._make_knot()
        zero = ScadaPayload(metadata=_SERIES.metadata, data=np.zeros(10))
        with self.assertRaisesRegex(ValueError, "production"):
            await knot.process(
                energy_consumption=_SERIES, production=zero, baseline_kwh_per_boe=25.0
            )
