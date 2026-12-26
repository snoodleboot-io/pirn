"""``PermeabilityEstimator`` — estimate permeability from porosity / Sw curves.

Algorithm:
    1. Receive a LASPayload and a ``method`` string selecting the
       permeability correlation.
    2. Validate that ``method`` is one of ``timur``, ``coates``, or
       ``wyllie_rose``.
    3. Locate the porosity curve (first of PHI_density, PHI_neutron,
       PHI_density_neutron, NPHI) and the irreducible water saturation curve
       (first of SW_archie, SW_simandoux, SW_indonesia, SW_waxman_smits);
       a payload with no Sw curve raises ``ValueError`` (no Swi is assumed).
    4. Apply the selected empirical correlation to compute a permeability curve.
    5. Return a LASPayload augmented with the computed permeability curve.

Math:
    Timur permeability correlation:

    $$k = \\frac{0.136 \\, \\phi^{4.4}}{S_{wirr}^2} \\quad [\\text{mD}]$$

    Coates permeability correlation:

    $$k = \\left(\\frac{\\phi^2}{C}\\right)^2
      \\left(\\frac{\\phi - S_{wirr}}{S_{wirr}}\\right)^2 \\quad [\\text{mD}]$$

References:
    - Timur, A. (1968). An investigation of permeability, porosity, and
      residual water saturation relationships for sandstone reservoirs.
      *The Log Analyst*, 9(4), 8-17.
    - Coates, G.R. & Dumanoir, J.L. (1974). A new approach to improved log-
      derived permeability. *The Log Analyst*, 15(1), 17-31.
"""

from __future__ import annotations

from typing import Any, ClassVar

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.las_file import LASFile
from pirn_oilgas.types.las_payload import LASPayload


class PermeabilityEstimator(Knot):
    """Estimate a permeability curve using a configured correlation."""

    _porosity_curve_priority: ClassVar[tuple[str, ...]] = (
        "PHI_density",
        "PHI_neutron",
        "PHI_density_neutron",
        "NPHI",
    )
    _sw_curve_priority: ClassVar[tuple[str, ...]] = (
        "SW_archie",
        "SW_simandoux",
        "SW_indonesia",
        "SW_waxman_smits",
    )
    _eps: ClassVar[float] = 1e-9

    @staticmethod
    def _find_porosity_curve(curve_data: dict[str, np.ndarray]) -> np.ndarray:
        for name in PermeabilityEstimator._porosity_curve_priority:
            if name in curve_data:
                return curve_data[name]
        raise ValueError(
            "PermeabilityEstimator: no porosity curve found in curve_data; "
            "run PorosityCalculator first"
        )

    @staticmethod
    def _find_swi(curve_data: dict[str, np.ndarray]) -> np.ndarray:
        for name in PermeabilityEstimator._sw_curve_priority:
            if name in curve_data:
                return curve_data[name]
        raise ValueError(
            "PermeabilityEstimator: no water-saturation curve found in curve_data; "
            "run WaterSaturationCalculator first"
        )

    def __init__(
        self,
        *,
        payload: Knot,
        method: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(payload=payload, method=method, _config=_config, **kwargs)

    async def process(self, payload: LASPayload, method: str, **_: Any) -> LASPayload:
        """Compute a permeability curve from porosity and Sw inputs and return an augmented LASPayload.

        Args:
            payload: LASPayload providing the porosity and water-saturation curves.
            method: Permeability correlation; must be one of ``timur``,
                ``coates``, or ``wyllie_rose``.

        Returns:
            LASPayload with a permeability curve named ``K_{method}`` appended.

        Raises:
            ValueError: If ``method`` is unknown, or the porosity or water-saturation
                curve is missing.
        """
        _valid_methods = frozenset({"timur", "coates", "wyllie_rose"})
        if method not in _valid_methods:
            raise ValueError(
                f"PermeabilityEstimator: method must be one of {sorted(_valid_methods)}"
            )

        curve_data = payload.data
        phi = PermeabilityEstimator._find_porosity_curve(curve_data)
        swi = PermeabilityEstimator._find_swi(curve_data)

        if method == "timur":
            permeability_curve = np.maximum(
                0.136 * phi**4.4 / (swi**2 + PermeabilityEstimator._eps), 0.0
            )
        elif method == "coates":
            coates_constant = 0.0314
            permeability_curve = np.maximum(
                (phi**2 / coates_constant) ** 2
                * ((phi - swi) / (swi + PermeabilityEstimator._eps)) ** 2,
                0.0,
            )
        else:
            permeability_curve = np.maximum(
                250.0 * phi**3 / (swi + PermeabilityEstimator._eps) ** 2, 0.0
            )

        mnemonic = f"K_{method}"
        new_curve_data = {**curve_data, mnemonic: permeability_curve}
        return LASPayload(
            metadata=LASFile(
                well_id=payload.metadata.well_id,
                curves=(*payload.metadata.curves, mnemonic),
                depth_unit=payload.metadata.depth_unit,
            ),
            data=new_curve_data,
        )
