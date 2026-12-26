"""Unit tests for :class:`SegyHeaderParser`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.segy_header_parser import SegyHeaderParser
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyVolume(volume_id="v")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> SegyHeaderParser:
        return SegyHeaderParser(
            volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the volume missing-input check
            _config=KnotConfig(id="hp", validate_io=False),
        )

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "SegyHeaderParser"):
            await knot.process(volume=_VOLUME)
