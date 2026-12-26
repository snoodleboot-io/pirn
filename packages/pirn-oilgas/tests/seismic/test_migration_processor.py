"""Unit tests for :class:`MigrationProcessor`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.seismic.migration_processor import MigrationProcessor
from pirn_oilgas.types.segy_payload import SegyPayload
from pirn_oilgas.types.segy_volume import SegyVolume

_VOLUME = SegyPayload(metadata=SegyVolume(volume_id="vol"), data=np.zeros((1, 1), dtype=np.float32))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, method: str = "kirchhoff") -> MigrationProcessor:
        return MigrationProcessor(
            volume=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the volume missing-input check
            method=method,
            _config=KnotConfig(id="mig", validate_io=False),
        )

    async def test_rejects_invalid_method(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "method"):
            await knot.process(volume=_VOLUME, method="not_a_method")

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "MigrationProcessor"):
            await knot.process(volume=_VOLUME, method="kirchhoff")

    async def test_every_valid_method_raises_not_implemented(self) -> None:
        for method in ("kirchhoff", "rtm", "phase_shift", "stolt"):
            knot = self._make_knot(method=method)
            with self.assertRaisesRegex(NotImplementedError, "MigrationProcessor"):
                await knot.process(volume=_VOLUME, method=method)
