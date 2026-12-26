"""``VelocityModelBuilder`` — build a 3D velocity model from semblance picks and well control.

Algorithm:
    1. Receive semblance velocity picks, well-derived velocity control
       points, and an ``interpolation_method`` string.
    2. Validate that ``interpolation_method`` is one of ``kriging``,
       ``idw``, or ``natural_neighbor``.
    3. Raise ``NotImplementedError`` for ``kriging`` and ``natural_neighbor``;
       only ``idw`` is implemented. Nothing substitutes for them.
    4. Merge semblance picks and well-control points into a common node set;
       every node must carry ``velocity_m_s``, ``inline`` and ``xline``.
    5. Interpolate velocity by IDW at the centroid of the node positions.
    6. Return the velocity model with node count, velocity range and the
       interpolated velocity.

Math:
    Inverse-distance weighted (IDW) interpolation at point :math:`\\mathbf{x}`:

    $$v(\\mathbf{x}) = \\frac{\\sum_i w_i v_i}{\\sum_i w_i}, \\quad
      w_i = \\|\\mathbf{x} - \\mathbf{x}_i\\|^{-p}$$

References:
    - Cressie, N.A.C. (1993). *Statistics for Spatial Data*, revised ed.
      Wiley-Interscience, Chapter 3 (kriging methods).
    - Shepherd, D. (1968). A two-dimensional interpolation function for
      irregularly-spaced data. *ACM National Conference Proceedings*,
      517-524. ACM-DL-1968-8028.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class VelocityModelBuilder(Knot):
    """Interpolate a 3D velocity model from semblance picks constrained by well velocities."""

    @staticmethod
    def _idw_interpolate(
        nodes: list[dict[str, Any]], query_inline: float, query_xline: float, power: float = 2.0
    ) -> float:
        weights: list[float] = []
        vels: list[float] = []
        for nd in nodes:
            dx = float(nd["inline"]) - query_inline
            dy = float(nd["xline"]) - query_xline
            dist = math.sqrt(dx * dx + dy * dy)
            if dist < 1e-9:
                return float(nd["velocity_m_s"])
            weights.append(1.0 / dist**power)
            vels.append(float(nd["velocity_m_s"]))
        weight_arr = np.asarray(weights)
        vel_arr = np.asarray(vels)
        return float(np.dot(weight_arr, vel_arr) / np.sum(weight_arr))

    def __init__(
        self,
        *,
        semblance_picks: Knot,
        well_velocities: Knot,
        interpolation_method: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            semblance_picks=semblance_picks,
            well_velocities=well_velocities,
            interpolation_method=interpolation_method,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        semblance_picks: list[dict[str, Any]],
        well_velocities: list[dict[str, Any]],
        interpolation_method: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Build a velocity model by interpolating semblance picks with well velocity control.

        Args:
            semblance_picks: List of velocity pick dicts from semblance analysis.
            well_velocities: List of well-derived velocity control point dicts.
            interpolation_method: One of ``kriging``, ``idw``, or
                ``natural_neighbor``.

        Returns:
            Dict with ``velocity_model`` (dict with ``nodes`` (int),
            ``min_vel_m_s`` (float), ``max_vel_m_s`` (float),
            ``interpolated_vel_m_s`` (float, the IDW estimate at the centroid of
            the node inline/xline positions)) and ``method`` (str).

        Raises:
            ValueError: If ``interpolation_method`` is unknown, there are no nodes,
                or a node lacks ``velocity_m_s``, ``inline`` or ``xline``.
            NotImplementedError: If ``interpolation_method`` is ``kriging`` or
                ``natural_neighbor``; only ``idw`` is implemented.
        """
        valid_methods: frozenset[str] = frozenset({"kriging", "idw", "natural_neighbor"})
        if interpolation_method not in valid_methods:
            raise ValueError(
                f"VelocityModelBuilder: interpolation_method must be one of {sorted(valid_methods)}"
            )
        if interpolation_method != "idw":
            raise NotImplementedError(
                f"VelocityModelBuilder: interpolation_method {interpolation_method!r} is not "
                "implemented yet (kriging needs a fitted variogram, natural_neighbor needs a "
                "Voronoi/Delaunay interpolator); only 'idw' is available and no other method "
                "is substituted for it"
            )
        all_nodes = semblance_picks + well_velocities
        for node in all_nodes:
            for key in ("velocity_m_s", "inline", "xline"):
                if key not in node:
                    raise ValueError(
                        f"VelocityModelBuilder: required field {key!r} missing from a velocity node"
                    )
        if not all_nodes:
            raise ValueError("VelocityModelBuilder: at least one velocity node is required")
        all_vels: list[float] = [float(n["velocity_m_s"]) for n in all_nodes]
        q_inline = float(np.mean([float(n["inline"]) for n in all_nodes]))
        q_xline = float(np.mean([float(n["xline"]) for n in all_nodes]))
        interpolated_vel = VelocityModelBuilder._idw_interpolate(all_nodes, q_inline, q_xline)
        return {
            "velocity_model": {
                "nodes": len(all_nodes),
                "min_vel_m_s": min(all_vels),
                "max_vel_m_s": max(all_vels),
                "interpolated_vel_m_s": interpolated_vel,
            },
            "method": interpolation_method,
        }
