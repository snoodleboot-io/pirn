"""Unit tests for :class:`FaultDetector`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.fault_detector import FaultDetector
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> FaultDetector:
        return FaultDetector(
            attribute_volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the attribute_volume missing-input check
            coherence_threshold=0.5,
            _config=KnotConfig(id="fd", validate_io=False),
        )

    async def test_rejects_non_numeric_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "coherence_threshold"):
            await knot.process(attribute_volume=_VOLUME, coherence_threshold="x")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the coherence_threshold type guard

    async def test_rejects_out_of_range_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, r"\[0, 1\]"):
            await knot.process(attribute_volume=_VOLUME, coherence_threshold=2.0)

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "FaultDetector"):
            await knot.process(attribute_volume=_VOLUME, coherence_threshold=0.5)
