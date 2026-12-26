"""Unit tests for :class:`VelocityAnalyzer`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.velocity_analyzer import VelocityAnalyzer
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_GATHER = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> VelocityAnalyzer:
        return VelocityAnalyzer(
            gather=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the gather missing-input check
            initial_velocity_m_s=2200.0,
            _config=KnotConfig(id="va", validate_io=False),
        )

    async def test_rejects_non_numeric_velocity(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "initial_velocity_m_s"):
            await knot.process(gather=_GATHER, initial_velocity_m_s="fast")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the gather type guard

    async def test_rejects_non_positive_velocity(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "positive"):
            await knot.process(gather=_GATHER, initial_velocity_m_s=-1.0)

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "VelocityAnalyzer"):
            await knot.process(gather=_GATHER, initial_velocity_m_s=2200.0)
