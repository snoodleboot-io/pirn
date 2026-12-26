"""``GasChromatographyAnalyzer`` — parse GC analysis results to compute component mole fractions and heating value.

Algorithm:
    1. Receive a ``gc_report`` dict and a ``normalize_fractions`` bool.
    2. Validate that ``gc_report`` is a dict, ``normalize_fractions`` is a bool,
       ``total_area`` is positive and ``components`` is non-empty.
    3. Extract component area percentages and convert to raw mole fractions by
       normalising against total area.
    4. If ``normalize_fractions`` is True, renormalise so all fractions sum to 1.
    5. From the fractions renormalised to sum to 1, compute the ideal-gas gross
       heating value and the specific gravity (relative to air) with the GPA 2145
       heating values and molar masses in ``component_properties``.
    6. Return mole fractions, gross heating value, and specific gravity.

Component names are matched case-insensitively against ``component_properties``;
any other name raises ``ValueError`` because its heating value and molar mass are
unknown.

Math:
    Raw mole fraction for component :math:`i`:

    $$x_i^{\\text{raw}} = \\frac{A_i}{A_{\\text{total}}} \\times 100$$

    Normalised fraction:

    $$x_i = \\frac{x_i^{\\text{raw}}}{\\sum_j x_j^{\\text{raw}}}$$

    Gross heating value and specific gravity of the mixture:

    $$\\mathrm{GHV} = \\sum_i y_i \\, \\mathrm{GHV}_i, \\qquad
      G = \\frac{\\sum_i y_i M_i}{28.9625}$$

    The heating values are ideal-gas values at 60 degF and 14.696 psia; no
    compressibility correction is applied.

References:
    - GPA Midstream 2145-16 — Table of Physical Properties for Hydrocarbons and
      Other Compounds of Interest to the Natural Gas Industry.
    - ASTM D1945-14 — Standard Method for Analysis of Natural Gas by Gas
      Chromatography.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class GasChromatographyAnalyzer(Knot):
    """Parse GC analysis results to compute mole fractions and gross heating value."""

    # Per component: (ideal-gas gross heating value in Btu/scf, molar mass in g/mol),
    # GPA 2145 at 60 degF and 14.696 psia.
    component_properties: ClassVar[dict[str, tuple[float, float]]] = {
        "methane": (1010.0, 16.043),
        "ethane": (1769.6, 30.070),
        "propane": (2516.1, 44.097),
        "isobutane": (3251.9, 58.123),
        "n_butane": (3262.3, 58.123),
        "isopentane": (4000.9, 72.150),
        "n_pentane": (4008.7, 72.150),
        "n_hexane": (4755.9, 86.177),
        "nitrogen": (0.0, 28.013),
        "carbon_dioxide": (0.0, 44.010),
        "hydrogen_sulfide": (637.1, 34.082),
    }
    # Molar mass of dry air (g/mol), the specific-gravity reference.
    air_molar_mass: ClassVar[float] = 28.9625

    def __init__(
        self,
        *,
        gc_report: Knot,
        normalize_fractions: Knot | bool = True,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            gc_report=gc_report,
            normalize_fractions=normalize_fractions,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        gc_report: dict[str, Any],
        normalize_fractions: bool = True,
        **_: Any,
    ) -> dict[str, Any]:
        """Parse GC report to compute mole fractions, gross heating value, and specific gravity.

        Args:
            gc_report: Dict with keys ``components`` (list of dicts with ``name`` and
                ``area_percent``) and ``total_area`` (float).
            normalize_fractions: If True, renormalise fractions to sum to 1.

        Returns:
            Dict with ``mole_fractions`` (dict[str, float]),
            ``gross_heating_value_btu_scf`` (float, ideal gas), and
            ``specific_gravity`` (float, relative to air).

        Raises:
            TypeError: If ``gc_report`` is not a dict or ``normalize_fractions`` is not a bool.
            ValueError: If a required field is missing, ``total_area`` is not positive,
                ``components`` is empty, or a component name is unknown.
        """
        if not isinstance(gc_report, dict):
            raise TypeError("GasChromatographyAnalyzer: gc_report must be a dict")
        if not isinstance(normalize_fractions, bool):
            raise TypeError("GasChromatographyAnalyzer: normalize_fractions must be a bool")
        if "components" not in gc_report:
            raise ValueError(
                "GasChromatographyAnalyzer: required field 'components' missing from input"
            )
        if "total_area" not in gc_report:
            raise ValueError(
                "GasChromatographyAnalyzer: required field 'total_area' missing from input"
            )
        components: list[dict[str, Any]] = gc_report["components"]
        total_area = float(gc_report["total_area"])
        if total_area <= 0.0:
            raise ValueError("GasChromatographyAnalyzer: total_area must be positive")
        if not components:
            raise ValueError("GasChromatographyAnalyzer: components must be non-empty")
        raw: dict[str, float] = {
            c["name"]: float(c["area_percent"]) / total_area * 100.0 for c in components
        }
        total = sum(raw.values())
        if total <= 0.0:
            raise ValueError(
                "GasChromatographyAnalyzer: component areas must sum to a positive value"
            )
        normalised = {k: v / total for k, v in raw.items()}
        gross_heating_value = 0.0
        molar_mass = 0.0
        for name, fraction in normalised.items():
            props = GasChromatographyAnalyzer.component_properties.get(name.lower())
            if props is None:
                raise ValueError(
                    f"GasChromatographyAnalyzer: unknown component {name!r}; expected one of "
                    f"{sorted(GasChromatographyAnalyzer.component_properties)}"
                )
            gross_heating_value += fraction * props[0]
            molar_mass += fraction * props[1]
        return {
            "mole_fractions": normalised if normalize_fractions else raw,
            "gross_heating_value_btu_scf": gross_heating_value,
            "specific_gravity": molar_mass / GasChromatographyAnalyzer.air_molar_mass,
        }
