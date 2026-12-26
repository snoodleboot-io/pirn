"""``DirectionalDrillingPlanner`` — plan a directional well to a target.

Not implemented yet. This knot will: plan a minimum-curvature directional trajectory from the
current path to a target. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - IADC Well Control Manual (7th ed., 2021), Section 5 (directional
      drilling fundamentals).
    - Bourgoyne, A.T. et al. (1986). *Applied Drilling Engineering*. SPE
      Textbook Series Vol. 2, Chapter 8 (directional drilling).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.well_path_3d import WellPath3D


class DirectionalDrillingPlanner(Knot):
    """Plan a directional well to a target geometry from a current well path; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        current_path: Knot,
        target_x: Knot | float,
        target_y: Knot | float,
        target_z: Knot | float,
        max_dogleg_deg_per_30m: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            current_path=current_path,
            target_x=target_x,
            target_y=target_y,
            target_z=target_z,
            max_dogleg_deg_per_30m=max_dogleg_deg_per_30m,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        current_path: WellPath3D,
        target_x: float,
        target_y: float,
        target_z: float,
        max_dogleg_deg_per_30m: float,
        **_: Any,
    ) -> WellPath3D:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            current_path: Current 3-D well path used as the planning starting point.
            target_x: Target easting coordinate (m or ft).
            target_y: Target northing coordinate (m or ft).
            target_z: Target true vertical depth coordinate (m or ft).
            max_dogleg_deg_per_30m: Positive maximum dogleg severity (degrees per 30 m).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("target_x", target_x),
            ("target_y", target_y),
            ("target_z", target_z),
            ("max_dogleg_deg_per_30m", max_dogleg_deg_per_30m),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"DirectionalDrillingPlanner: {label} must be numeric")
        if max_dogleg_deg_per_30m <= 0.0:
            raise ValueError("DirectionalDrillingPlanner: max_dogleg_deg_per_30m must be positive")
        raise NotImplementedError(
            "DirectionalDrillingPlanner: not implemented yet (a minimum-curvature trajectory solver "
            "from the current survey station to the target under the dogleg limit, while a WellPath3D"
            " reference carries only a point count); no synthetic result is produced"
        )
