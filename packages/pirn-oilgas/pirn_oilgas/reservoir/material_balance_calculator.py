"""``MaterialBalanceCalculator`` — solve for original oil / gas in place.

Not implemented yet. This knot will: solve the Havlena-Odeh material balance for original oil
and gas in place. ``process()`` validates its inputs and then raises ``NotImplementedError``; no
synthetic result is produced.

References:
    - Havlena, D. & Odeh, A.S. (1963). The material balance as an equation
      of a straight line. *JPT*, 15(8), 896-900. SPE-559-PA.
    - Dake, L.P. (1983). *Fundamentals of Reservoir Engineering*. Elsevier,
      Chapter 9 (material balance methods).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.pvt_table import PVTTable


class MaterialBalanceCalculator(Knot):
    """Solve a Havlena-Odeh-style material balance for OOIP / OGIP; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        pvt: Knot,
        cumulative_oil_stb: Knot | float,
        cumulative_gas_mscf: Knot | float,
        cumulative_water_stb: Knot | float,
        average_pressure_psi: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            pvt=pvt,
            cumulative_oil_stb=cumulative_oil_stb,
            cumulative_gas_mscf=cumulative_gas_mscf,
            cumulative_water_stb=cumulative_water_stb,
            average_pressure_psi=average_pressure_psi,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        pvt: PVTTable,
        cumulative_oil_stb: float,
        cumulative_gas_mscf: float,
        cumulative_water_stb: float,
        average_pressure_psi: float,
        **_: Any,
    ) -> dict[str, float]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            pvt: PVT lookup table providing fluid-property correlations.
            cumulative_oil_stb: Non-negative cumulative oil production (STB).
            cumulative_gas_mscf: Non-negative cumulative gas production (MSCF).
            cumulative_water_stb: Non-negative cumulative water production (STB).
            average_pressure_psi: Non-negative average reservoir pressure (psia).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("cumulative_oil_stb", cumulative_oil_stb),
            ("cumulative_gas_mscf", cumulative_gas_mscf),
            ("cumulative_water_stb", cumulative_water_stb),
            ("average_pressure_psi", average_pressure_psi),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"MaterialBalanceCalculator: {label} must be numeric")
            if value < 0.0:
                raise ValueError(f"MaterialBalanceCalculator: {label} must be non-negative")
        raise NotImplementedError(
            "MaterialBalanceCalculator: not implemented yet (Havlena-Odeh needs pressure-dependent "
            "Bo/Rs/Bg lookups, which PVTTable (a reference without data) does not provide); no "
            "synthetic result is produced"
        )
