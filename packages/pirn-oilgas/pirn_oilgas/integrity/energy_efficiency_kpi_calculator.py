"""``EnergyEfficiencyKpiCalculator`` — compute energy / production efficiency KPIs.

Algorithm:
    1. Receive aligned ScadaPayloads for energy consumption (kWh) and
       hydrocarbon production (boe).
    2. Sum energy and production over the common period.
    3. Compute kWh/boe and normalise to an energy intensity index.
    4. Return a dict with ``kwh_per_boe`` and ``energy_intensity_index``.

Math:
    $$\\text{kWh/boe} = \\frac{\\sum_t E(t)}{\\sum_t P(t)}$$

    $$\\text{EII} = \\frac{\\text{kWh/boe}}{\\text{kWh/boe}_{\\text{baseline}}}$$

    where :math:`E(t)` is energy consumed at time :math:`t` (kWh) and
    :math:`P(t)` is production at time :math:`t` (boe).

References:
    - IOGP Report 2019e — Energy Efficiency in Oil and Gas Operations.
    - API RP 100-2 — Hydraulic Fracturing — Well Integrity and Fracture
      Containment, Appendix D (energy monitoring KPIs).
"""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.scada_payload import ScadaPayload


class EnergyEfficiencyKpiCalculator(Knot):
    """Compute kWh / boe and similar energy-per-production efficiency KPIs."""

    def __init__(
        self,
        *,
        energy_consumption: Knot,
        production: Knot,
        baseline_kwh_per_boe: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            energy_consumption=energy_consumption,
            production=production,
            baseline_kwh_per_boe=baseline_kwh_per_boe,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        energy_consumption: ScadaPayload,
        production: ScadaPayload,
        baseline_kwh_per_boe: float,
        **_: Any,
    ) -> dict[str, float]:
        """Compute kWh/boe and energy intensity index from the energy and production time series and return the KPI dict.

        Args:
            energy_consumption: ScadaPayload of energy consumption readings
                (kWh) aligned to the production period.
            production: ScadaPayload of hydrocarbon production volumes (boe)
                over the same period.
            baseline_kwh_per_boe: Positive reference intensity (kWh per boe) that the
                index is normalised by, for example a company or IOGP benchmark.
                There is no default.

        Returns:
            Dict with ``kwh_per_boe`` and ``energy_intensity_index`` KPI values.

        Raises:
            TypeError: If a payload is not a ScadaPayload or the baseline is not numeric.
            ValueError: If the baseline is not positive or total production is not positive.
        """
        if not isinstance(baseline_kwh_per_boe, (int, float)):
            raise TypeError("EnergyEfficiencyKpiCalculator: baseline_kwh_per_boe must be numeric")
        if baseline_kwh_per_boe <= 0.0:
            raise ValueError("EnergyEfficiencyKpiCalculator: baseline_kwh_per_boe must be positive")
        if not isinstance(energy_consumption, ScadaPayload):
            raise TypeError(
                "EnergyEfficiencyKpiCalculator: energy_consumption must be a ScadaPayload"
            )
        if not isinstance(production, ScadaPayload):
            raise TypeError("EnergyEfficiencyKpiCalculator: production must be a ScadaPayload")

        return await asyncio.to_thread(
            self._compute,
            energy_consumption,
            production,
            float(baseline_kwh_per_boe),
        )

    @staticmethod
    def _compute(
        energy_consumption: ScadaPayload, production: ScadaPayload, baseline: float
    ) -> dict[str, float]:
        aligned_count = min(len(energy_consumption.data), len(production.data))

        # Sample values are instantaneous readings (kW and bbl/day respectively);
        # multiply by interval duration to convert to energy (kWh) and volume (boe).
        e_interval_hr = energy_consumption.metadata.sample_interval_sec / 3600.0
        p_interval_day = production.metadata.sample_interval_sec / 86400.0

        total_kwh = float(np.sum(energy_consumption.data[:aligned_count]) * e_interval_hr)
        total_boe = float(np.sum(production.data[:aligned_count]) * p_interval_day)

        if total_boe <= 0.0:
            raise ValueError("EnergyEfficiencyKpiCalculator: total production must be positive")
        kwh_per_boe = total_kwh / total_boe
        eii = kwh_per_boe / baseline

        return {
            "kwh_per_boe": float(kwh_per_boe),
            "energy_intensity_index": float(eii),
        }
