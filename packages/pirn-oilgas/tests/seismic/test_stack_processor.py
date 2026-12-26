"""Unit tests for :class:`StackProcessor`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.stack_processor import StackProcessor
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_GATHER = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> StackProcessor:
        return StackProcessor(
            gather=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the gather missing-input check
            _config=KnotConfig(id="st", validate_io=False),
        )

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "StackProcessor"):
            await knot.process(gather=_GATHER)
