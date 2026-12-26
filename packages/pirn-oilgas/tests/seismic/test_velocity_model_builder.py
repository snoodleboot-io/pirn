"""Unit tests for :class:`VelocityModelBuilder`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.velocity_model_builder import VelocityModelBuilder

_SEMBLANCE: list[dict[str, Any]] = [
    {"inline": 0, "xline": 0, "time_ms": 1000.0, "velocity_m_s": 2000.0},
    {"inline": 4, "xline": 0, "time_ms": 2000.0, "velocity_m_s": 2500.0},
]
_WELL_VEL: list[dict[str, Any]] = [
    {"well_id": "W-1", "inline": 2, "xline": 0, "depth_m": 1000.0, "velocity_m_s": 2100.0}
]


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, interpolation_method: str = "idw") -> VelocityModelBuilder:
        return VelocityModelBuilder(
            semblance_picks=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the semblance_picks missing-input check
            well_velocities=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the well_velocities missing-input check
            interpolation_method=interpolation_method,
            _config=KnotConfig(id="vmb", validate_io=False),
        )

    async def test_rejects_invalid_interpolation_method(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "interpolation_method"):
            await knot.process(
                semblance_picks=_SEMBLANCE,
                well_velocities=_WELL_VEL,
                interpolation_method="bicubic",
            )

    async def test_returns_velocity_model(self) -> None:
        knot = self._make_knot()
        out = await knot.process(
            semblance_picks=_SEMBLANCE,
            well_velocities=_WELL_VEL,
            interpolation_method="idw",
        )
        assert out["method"] == "idw"
        assert "velocity_model" in out
        assert out["velocity_model"]["nodes"] == 3
        assert out["velocity_model"]["min_vel_m_s"] == 2000.0
        assert out["velocity_model"]["max_vel_m_s"] == 2500.0

    async def test_idw_at_centroid_weights_by_distance(self) -> None:
        knot = self._make_knot()
        out = await knot.process(
            semblance_picks=[
                {"inline": 0, "xline": 0, "velocity_m_s": 2000.0},
                {"inline": 10, "xline": 0, "velocity_m_s": 3000.0},
            ],
            well_velocities=[{"inline": 2, "xline": 0, "velocity_m_s": 2000.0}],
            interpolation_method="idw",
        )
        centroid = (0 + 10 + 2) / 3
        weights = [1 / centroid**2, 1 / (10 - centroid) ** 2, 1 / (centroid - 2) ** 2]
        expected = (2000.0 * weights[0] + 3000.0 * weights[1] + 2000.0 * weights[2]) / sum(weights)
        assert abs(out["velocity_model"]["interpolated_vel_m_s"] - expected) < 1e-6

    async def test_unimplemented_methods_raise_instead_of_falling_back(self) -> None:
        for method in ("kriging", "natural_neighbor"):
            knot = self._make_knot(method)
            with self.assertRaisesRegex(NotImplementedError, "VelocityModelBuilder"):
                await knot.process(
                    semblance_picks=_SEMBLANCE,
                    well_velocities=_WELL_VEL,
                    interpolation_method=method,
                )

    async def test_rejects_node_without_velocity(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "velocity_m_s"):
            await knot.process(
                semblance_picks=[{"inline": 0, "xline": 0}],
                well_velocities=[],
                interpolation_method="idw",
            )

    async def test_rejects_empty_nodes(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "at least one"):
            await knot.process(semblance_picks=[], well_velocities=[], interpolation_method="idw")
