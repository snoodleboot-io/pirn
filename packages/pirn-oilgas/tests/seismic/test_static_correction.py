"""Unit tests for :class:`StaticCorrection`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.static_correction import StaticCorrection
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_GATHER = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> StaticCorrection:
        return StaticCorrection(
            gather=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the gather missing-input check
            datum_elevation_m=200.0,
            replacement_velocity_m_s=1800.0,
            _config=KnotConfig(id="sc", validate_io=False),
        )

    async def test_rejects_non_numeric_datum(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "datum_elevation_m"):
            await knot.process(
                gather=_GATHER,
                datum_elevation_m="hi",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the datum_elevation_m type guard
                replacement_velocity_m_s=2000.0,
            )

    async def test_rejects_non_positive_velocity(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "positive"):
            await knot.process(
                gather=_GATHER,
                datum_elevation_m=100.0,
                replacement_velocity_m_s=0.0,
            )

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "StaticCorrection"):
            await knot.process(
                gather=_GATHER,
                datum_elevation_m=200.0,
                replacement_velocity_m_s=1800.0,
            )
