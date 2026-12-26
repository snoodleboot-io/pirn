"""``CasingDesignEvaluator`` — evaluate a casing design against a load case.

Not implemented yet. This knot will: evaluate burst, collapse and tension safety factors of a
casing design against the applied loads. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - API Specification 5CT (11th ed., 2018) — Specification for Casing and
      Tubing (burst and collapse ratings).
    - Prentice, C.M. (1970). Maximum load casing design. *JPT*, 22(7),
      805-811. SPE-2560-PA.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.well_path_3d import WellPath3D


class CasingDesignEvaluator(Knot):
    """Evaluate a casing design against burst, collapse, and tension limits; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        well_path: Knot,
        burst_limit_psi: Knot | float,
        collapse_limit_psi: Knot | float,
        tension_limit_lbf: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            well_path=well_path,
            burst_limit_psi=burst_limit_psi,
            collapse_limit_psi=collapse_limit_psi,
            tension_limit_lbf=tension_limit_lbf,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        well_path: WellPath3D,
        burst_limit_psi: float,
        collapse_limit_psi: float,
        tension_limit_lbf: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            well_path: 3-D well path providing geometry and depth context.
            burst_limit_psi: Positive burst pressure rating in psi.
            collapse_limit_psi: Positive collapse pressure rating in psi.
            tension_limit_lbf: Positive tension load rating in lbf.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("burst_limit_psi", burst_limit_psi),
            ("collapse_limit_psi", collapse_limit_psi),
            ("tension_limit_lbf", tension_limit_lbf),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"CasingDesignEvaluator: {label} must be numeric")
            if value <= 0.0:
                raise ValueError(f"CasingDesignEvaluator: {label} must be positive")
        raise NotImplementedError(
            "CasingDesignEvaluator: not implemented yet (burst, collapse and tension loads computed "
            "from the true vertical depth, mud weights and string weight of the well path, while a "
            "WellPath3D reference carries only a point count); no synthetic result is produced"
        )
