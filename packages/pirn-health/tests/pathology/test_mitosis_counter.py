"""Unit tests for :class:`MitosisCounter`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.pathology.mitosis_counter import MitosisCounter
from pirn_health.types.wsi_tile import WSITile
from pirn_health.types.wsi_tile_payload import WSITilePayload

_CFG = KnotConfig(id="m")
_TILE = WSITile(slide_id="S", tile_x=0, tile_y=0, level=0, width=512, height=512)
_PAYLOAD = WSITilePayload(metadata=_TILE, data=np.zeros((512, 512, 3), dtype=np.uint8))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> MitosisCounter:
        return MitosisCounter(tiles=(_PAYLOAD,), confidence_threshold=0.5, _config=_CFG)

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "tiles"):
            await knot.process(tiles=42, confidence_threshold=0.5)  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_payload(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "WSITilePayload"):
            await knot.process(tiles=[_TILE], confidence_threshold=0.5)  # pyright: ignore[reportArgumentType]  # wrong payload type on purpose: decoder must reject it

    async def test_rejects_non_numeric_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "numeric"):
            await knot.process(tiles=(_PAYLOAD,), confidence_threshold="x")  # pyright: ignore[reportArgumentType]  # string on purpose: exercises the numeric type check

    async def test_rejects_out_of_range_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, r"\[0, 1\]"):
            await knot.process(tiles=(_PAYLOAD,), confidence_threshold=1.5)

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "MitosisCounter"):
            await knot.process(tiles=(_PAYLOAD,), confidence_threshold=0.5)
