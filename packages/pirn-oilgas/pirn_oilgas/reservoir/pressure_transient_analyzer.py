"""``PressureTransientAnalyzer`` — analyse pressure buildup/drawdown tests to estimate permeability and skin.

Not implemented yet. This knot will: estimate permeability, skin, wellbore storage and
productivity index from pressure-transient test data. ``process()`` validates its inputs and
then raises ``NotImplementedError``; no synthetic result is produced.

References:
    - Horner, D.R. (1951). Pressure build-up in wells. *Proc. Third World
      Petroleum Congress*, Section II, 503-523.
    - Earlougher, R.C. (1977). *Advances in Well Test Analysis*. SPE
      Monograph Volume 5.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class PressureTransientAnalyzer(Knot):
    """Estimate permeability, skin, and PI from pressure transient test data; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        test_data: Knot,
        wellbore_radius_ft: Knot | float,
        formation_thickness_ft: Knot | float,
        fluid_viscosity_cp: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            test_data=test_data,
            wellbore_radius_ft=wellbore_radius_ft,
            formation_thickness_ft=formation_thickness_ft,
            fluid_viscosity_cp=fluid_viscosity_cp,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        test_data: dict[str, Any],
        wellbore_radius_ft: float,
        formation_thickness_ft: float,
        fluid_viscosity_cp: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            test_data: Dict with ``time_hours`` (list[float]),
                ``pressure_psi`` (list[float]), and ``flow_rate_bopd`` (float).
            wellbore_radius_ft: Positive wellbore radius in feet.
            formation_thickness_ft: Positive formation thickness in feet.
            fluid_viscosity_cp: Positive fluid viscosity in centipoise.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("wellbore_radius_ft", wellbore_radius_ft),
            ("formation_thickness_ft", formation_thickness_ft),
            ("fluid_viscosity_cp", fluid_viscosity_cp),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"PressureTransientAnalyzer: {label} must be numeric")
            if value <= 0:
                raise ValueError(f"PressureTransientAnalyzer: {label} must be positive")
        if not isinstance(test_data, dict):
            raise TypeError("PressureTransientAnalyzer: test_data must be a dict")
        pressure_psi: list[float] = test_data.get("pressure_psi", [])
        delta_t_hr: list[float] = test_data.get("delta_t_hr", test_data.get("time_hours", []))
        if len(pressure_psi) == 0 or len(delta_t_hr) == 0:
            raise ValueError("PressureTransientAnalyzer: time series must not be empty")
        raise NotImplementedError(
            "PressureTransientAnalyzer: not implemented yet (Horner semi-log analysis with explicit "
            "fluid and test inputs, plus log-log derivative analysis for wellbore storage); no "
            "synthetic result is produced"
        )
