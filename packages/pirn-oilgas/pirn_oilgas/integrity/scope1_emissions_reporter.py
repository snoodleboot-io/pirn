"""``Scope1EmissionsReporter`` — aggregate Scope 1 GHG emissions from flaring, venting, and combustion.

Algorithm:
    1. Receive a list of upstream emission event dicts and ``co2_eq_factors``.
    2. For each event, retrieve ``gas_type``, ``volume_mcf``, and the
       CO2-equivalent factor for that gas type.
    3. Convert MCF to tonnes with the gas's own density at standard conditions,
       computed from its molar mass (``molar_masses_g_mol``); an unknown gas type
       raises ``ValueError``.
    4. Sum total CO2e and collect unique source types.
    5. Return total CO2e, event count, and source list.

Math:
    CO2-equivalent mass for one event:

    $$m_{\\text{CO2e}} = V_{\\text{MCF}} \\times f_{\\text{CO2e}} \\times \\rho_{\\text{MCF\\to t}}$$

    where :math:`V_{\\text{MCF}}` is volume in thousand cubic feet,
    :math:`f_{\\text{CO2e}}` is the global warming potential factor
    (e.g. 25 for CH4, 298 for N2O), and
    :math:`\\rho_{\\text{MCF\\to t}} = M \\cdot 1000 / 379.5 \\cdot 0.000453592`
    t/MCF for molar mass :math:`M` (g/mol), at 60 degF and 14.696 psia (379.5 scf
    per lb-mol). This gives about 0.0192 t/MCF for CH4 and 0.0526 for CO2 and N2O.

    The default GWP factors are the IPCC AR4 100-year values (CH4 25, N2O 298,
    CO2 1).

References:
    - IPCC (2014). *Fifth Assessment Report*, Working Group I, Annex II
      (GWP values for GHGs).
    - EPA 40 CFR Part 98, Subpart W — Petroleum and Natural Gas Systems.
    - GHG Protocol Corporate Standard (WRI/WBCSD, 2015), Chapter 5.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class Scope1EmissionsReporter(Knot):
    """Aggregate Scope 1 GHG emissions from upstream event records."""

    # Molar mass in g/mol (equivalently lb/lb-mol) per supported gas type.
    molar_masses_g_mol: ClassVar[dict[str, float]] = {
        "ch4": 16.043,
        "co2": 44.010,
        "n2o": 44.013,
    }
    # Standard-condition molar volume at 60 degF and 14.696 psia (scf per lb-mol).
    scf_per_lbmol: ClassVar[float] = 379.5
    # Metric tonnes per pound.
    tonnes_per_lb: ClassVar[float] = 0.000453592

    def __init__(
        self,
        *,
        events: Knot,
        co2_eq_factors: Knot | dict[str, float] | None = None,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            events=events,
            co2_eq_factors=co2_eq_factors,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        events: list[dict[str, Any]],
        co2_eq_factors: dict[str, float] | None = None,
        **_: Any,
    ) -> dict[str, Any]:
        """Aggregate GHG emissions from event records and return total CO2-equivalent.

        Args:
            events: List of event dicts, each with ``source_type`` (str),
                ``volume_mcf`` (float), and ``gas_type`` (str).
            co2_eq_factors: Optional dict mapping gas type to CO2-equivalent
                factor. Defaults to the IPCC AR4 100-year GWPs
                ``{"ch4": 25.0, "n2o": 298.0, "co2": 1.0}``.

        Returns:
            Dict with ``total_co2e_tonnes`` (float), ``event_count`` (int),
            and ``sources`` (list of str).

        Raises:
            TypeError: If ``co2_eq_factors`` is not a dict.
            ValueError: If an event has no ``gas_type``, an unknown gas type, or a gas
                type without a CO2-equivalent factor.
        """
        if co2_eq_factors is None:
            co2_eq_factors = {"ch4": 25.0, "n2o": 298.0, "co2": 1.0}
        if not isinstance(co2_eq_factors, dict):
            raise TypeError("Scope1EmissionsReporter: co2_eq_factors must be a dict")
        total_co2e = 0.0
        sources: list[str] = []
        for event in events:
            if "gas_type" not in event:
                raise ValueError("Scope1EmissionsReporter: required field 'gas_type' missing")
            gas_type: str = event["gas_type"]
            volume_mcf: float = float(event.get("volume_mcf", 0.0))
            if gas_type not in Scope1EmissionsReporter.molar_masses_g_mol:
                raise ValueError(
                    f"Scope1EmissionsReporter: unknown gas_type {gas_type!r}; expected one of "
                    f"{sorted(Scope1EmissionsReporter.molar_masses_g_mol)}"
                )
            if gas_type not in co2_eq_factors:
                raise ValueError(
                    f"Scope1EmissionsReporter: no CO2-equivalent factor for gas_type {gas_type!r}"
                )
            factor: float = co2_eq_factors[gas_type]
            tonnes_per_mcf = (
                Scope1EmissionsReporter.molar_masses_g_mol[gas_type]
                * 1000.0
                / Scope1EmissionsReporter.scf_per_lbmol
                * Scope1EmissionsReporter.tonnes_per_lb
            )
            total_co2e += volume_mcf * factor * tonnes_per_mcf
            src = event.get("source_type", "unknown")
            if src not in sources:
                sources.append(src)
        return {
            "total_co2e_tonnes": total_co2e,
            "event_count": len(events),
            "sources": sources,
        }
