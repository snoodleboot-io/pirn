"""``PetrophysicalEvaluator`` — top-level petrophysics interpretation.

Algorithm:
    1. Receive a LASPayload containing raw log curves.
    2. Compute volume of shale (VSH) from the gamma-ray curve.
    3. Compute effective porosity (PHIE) from RHOB (preferred) or an existing
       PHI curve, corrected for clay volume.
    4. Compute water saturation (SW) via the Archie equation using RT and the
       required ``rw``; a payload without RT raises ``ValueError`` (no saturation
       is assumed). ``rw``, ``gr_clean`` and ``gr_shale`` are required inputs;
       a, m, n, matrix density and fluid density default to conventional values.
    5. Return a LASPayload augmented with VSH, PHIE, and SW curves.

Math:
    Archie water saturation:

    $$S_w = \\left(\\frac{a \\, R_w}{\\phi^m \\, R_t}\\right)^{1/n}$$

    Volume of shale (linear gamma-ray index):

    $$V_{sh} = \\frac{GR - GR_{clean}}{GR_{shale} - GR_{clean}}$$

References:
    - Archie, G.E. (1942). The electrical resistivity log as an aid in
      determining some reservoir characteristics. *Trans. AIME*, 146,
      54-62. SPE-942054-G.
    - Dresser Industries (1979). *Log Interpretation Charts*. Dresser Atlas,
      Chapter 2 (porosity and fluid saturation).
"""

from __future__ import annotations

import asyncio
from typing import Any, ClassVar

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.las_file import LASFile
from pirn_oilgas.types.las_payload import LASPayload


class PetrophysicalEvaluator(Knot):
    """Run a basic petrophysics interpretation pass over a normalised LASPayload.

    The result is itself a :class:`LASPayload` whose ``curves`` and
    ``curve_data`` are augmented with the standard interpreted-log mnemonics.

    ``rw``, ``gr_clean`` and ``gr_shale`` are field-specific and have no default.
    The Archie constants (``tortuosity_factor`` a = 1, ``cementation_exponent`` m = 2,
    ``saturation_exponent`` n = 2), the matrix density (2.65 g/cc, sandstone) and the
    fluid density (1.0 g/cc, water) default to the conventional values; they are
    conventions, not measurements, and should be set for the formation at hand.
    """

    _eps: ClassVar[float] = 1e-9

    def __init__(
        self,
        *,
        payload: Knot,
        rw: Knot | float,
        gr_clean: Knot | float,
        gr_shale: Knot | float,
        tortuosity_factor: Knot | float = 1.0,
        cementation_exponent: Knot | float = 2.0,
        saturation_exponent: Knot | float = 2.0,
        matrix_density: Knot | float = 2.65,
        fluid_density: Knot | float = 1.0,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            payload=payload,
            rw=rw,
            gr_clean=gr_clean,
            gr_shale=gr_shale,
            tortuosity_factor=tortuosity_factor,
            cementation_exponent=cementation_exponent,
            saturation_exponent=saturation_exponent,
            matrix_density=matrix_density,
            fluid_density=fluid_density,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        payload: LASPayload,
        rw: float,
        gr_clean: float,
        gr_shale: float,
        tortuosity_factor: float = 1.0,
        cementation_exponent: float = 2.0,
        saturation_exponent: float = 2.0,
        matrix_density: float = 2.65,
        fluid_density: float = 1.0,
        **_: Any,
    ) -> LASPayload:
        """Run a petrophysics interpretation pass and return a LASPayload augmented with VSH, PHIE, and SW curves.

        Args:
            payload: LASPayload to run the interpretation pass over; must contain
                a ``GR`` curve, either ``RHOB`` or a ``PHI_*`` curve, and an ``RT`` curve.
            rw: Positive formation water resistivity (ohm.m); field-specific, no default.
            gr_clean: Gamma-ray reading of clean sand (API); field-specific, no default.
            gr_shale: Gamma-ray reading of shale (API); must exceed ``gr_clean``;
                field-specific, no default.
            tortuosity_factor: Archie ``a`` (conventional default 1.0).
            cementation_exponent: Archie ``m`` (conventional default 2.0).
            saturation_exponent: Archie ``n`` (conventional default 2.0).
            matrix_density: Matrix density in g/cc (conventional sandstone value 2.65).
            fluid_density: Fluid density in g/cc (conventional water value 1.0).

        Returns:
            LASPayload with ``VSH``, ``PHIE``, and ``SW`` curves appended.

        Raises:
            TypeError: If a numeric input is not numeric.
            ValueError: If a numeric input is not positive, ``gr_shale`` does not exceed
                ``gr_clean``, ``matrix_density`` does not exceed ``fluid_density``, or
                ``GR``, a porosity source (``RHOB`` or ``PHI_*``), or ``RT`` is missing.
        """
        for label, value in (
            ("rw", rw),
            ("gr_clean", gr_clean),
            ("gr_shale", gr_shale),
            ("tortuosity_factor", tortuosity_factor),
            ("cementation_exponent", cementation_exponent),
            ("saturation_exponent", saturation_exponent),
            ("matrix_density", matrix_density),
            ("fluid_density", fluid_density),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"PetrophysicalEvaluator: {label} must be numeric")
            if value <= 0.0:
                raise ValueError(f"PetrophysicalEvaluator: {label} must be positive")
        if gr_shale <= gr_clean:
            raise ValueError("PetrophysicalEvaluator: gr_shale must exceed gr_clean")
        if matrix_density <= fluid_density:
            raise ValueError("PetrophysicalEvaluator: matrix_density must exceed fluid_density")
        vsh, phie, sw = await asyncio.to_thread(
            PetrophysicalEvaluator._compute_curves,
            payload.data,
            float(rw),
            float(gr_clean),
            float(gr_shale),
            float(tortuosity_factor),
            float(cementation_exponent),
            float(saturation_exponent),
            float(matrix_density),
            float(fluid_density),
        )
        new_curve_data = {**payload.data, "VSH": vsh, "PHIE": phie, "SW": sw}
        return LASPayload(
            metadata=LASFile(
                well_id=payload.metadata.well_id,
                curves=(*payload.metadata.curves, "VSH", "PHIE", "SW"),
                depth_unit=payload.metadata.depth_unit,
            ),
            data=new_curve_data,
        )

    @staticmethod
    def _compute_curves(
        curve_data: dict[str, np.ndarray],
        rw: float,
        gr_clean: float,
        gr_shale: float,
        a: float,
        m: float,
        n: float,
        rho_ma: float,
        rho_fl: float,
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        if "GR" not in curve_data:
            raise ValueError("PetrophysicalEvaluator: need GR and either RHOB or a PHI curve")
        gr = curve_data["GR"]
        vsh = np.clip((gr - gr_clean) / (gr_shale - gr_clean), 0.0, 1.0)

        if "RHOB" in curve_data:
            phi_d = np.clip((rho_ma - curve_data["RHOB"]) / (rho_ma - rho_fl), 0.0, 1.0)
            phie = phi_d * (1.0 - vsh)
        else:
            phi_curve = next(
                (curve_data[k] for k in curve_data if k.startswith("PHI_")),
                None,
            )
            if phi_curve is None:
                raise ValueError("PetrophysicalEvaluator: need GR and either RHOB or a PHI curve")
            phie = phi_curve * (1.0 - vsh)

        if "RT" not in curve_data:
            raise ValueError("PetrophysicalEvaluator: need an RT curve to compute water saturation")
        rt = curve_data["RT"]
        sw = np.clip((a * rw / (phie**m * rt + PetrophysicalEvaluator._eps)) ** (1.0 / n), 0.0, 1.0)
        return vsh, phie, sw
