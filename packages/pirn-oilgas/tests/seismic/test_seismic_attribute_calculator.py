"""Unit tests for :class:`SeismicAttributeCalculator`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.seismic_attribute_calculator import (
    SeismicAttributeCalculator,
)
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, attribute: str = "envelope") -> SeismicAttributeCalculator:
        return SeismicAttributeCalculator(
            volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the volume missing-input check
            attribute=attribute,
            _config=KnotConfig(id="attr", validate_io=False),
        )

    async def test_rejects_invalid_attribute(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "attribute"):
            await knot.process(volume=_VOLUME, attribute="not_real")

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot(attribute="rms_amplitude")
        with self.assertRaisesRegex(NotImplementedError, "SeismicAttributeCalculator"):
            await knot.process(volume=_VOLUME, attribute="rms_amplitude")
