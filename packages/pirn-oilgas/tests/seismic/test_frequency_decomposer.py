"""Unit tests for :class:`FrequencyDecomposer`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.frequency_decomposer import FrequencyDecomposer
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> FrequencyDecomposer:
        return FrequencyDecomposer(
            volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the volume missing-input check
            center_frequencies_hz=(10.0, 30.0, 60.0),
            _config=KnotConfig(id="fd", validate_io=False),
        )

    async def test_rejects_empty_frequencies(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(volume=_VOLUME, center_frequencies_hz=())

    async def test_rejects_non_positive_frequency(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "positive"):
            await knot.process(volume=_VOLUME, center_frequencies_hz=(10.0, -5.0))

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "FrequencyDecomposer"):
            await knot.process(volume=_VOLUME, center_frequencies_hz=(10.0, 30.0, 60.0))
