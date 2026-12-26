"""Unit tests for :class:`SubvolumeExtractor`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.subvolume_extractor import SubvolumeExtractor
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> SubvolumeExtractor:
        return SubvolumeExtractor(
            volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the volume missing-input check
            inline_start=0,
            inline_end=10,
            xline_start=0,
            xline_end=20,
            sample_start=0,
            sample_end=30,
            _config=KnotConfig(id="sv", validate_io=False),
        )

    async def test_rejects_negative_index(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-negative"):
            await knot.process(
                volume=_VOLUME,
                inline_start=-1,
                inline_end=10,
                xline_start=0,
                xline_end=10,
                sample_start=0,
                sample_end=10,
            )

    async def test_rejects_non_increasing_inline_range(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "inline_end"):
            await knot.process(
                volume=_VOLUME,
                inline_start=10,
                inline_end=10,
                xline_start=0,
                xline_end=10,
                sample_start=0,
                sample_end=10,
            )

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "SubvolumeExtractor"):
            await knot.process(
                volume=_VOLUME,
                inline_start=0,
                inline_end=10,
                xline_start=0,
                xline_end=20,
                sample_start=0,
                sample_end=30,
            )
