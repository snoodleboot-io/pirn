"""Unit tests for :class:`TissueSegmenter`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.pathology.tissue_segmenter import TissueSegmenter
from pirn_health.types.wsi_tile import WSITile
from pirn_health.types.wsi_tile_payload import WSITilePayload

_CFG = KnotConfig(id="s")
_TILE = WSITile(slide_id="S", tile_x=0, tile_y=0, level=0, width=512, height=512)
_PAYLOAD = WSITilePayload(metadata=_TILE, data=np.zeros((512, 512, 3), dtype=np.uint8))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> TissueSegmenter:
        return TissueSegmenter(tiles=(_PAYLOAD,), threshold=0.5, _config=_CFG)

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "tiles"):
            await knot.process(tiles=42, threshold=0.5)  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_payload(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "WSITilePayload"):
            await knot.process(tiles=[_TILE], threshold=0.5)  # pyright: ignore[reportArgumentType]  # wrong payload type on purpose: decoder must reject it

    async def test_rejects_non_numeric_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "numeric"):
            await knot.process(tiles=(_PAYLOAD,), threshold="x")  # pyright: ignore[reportArgumentType]  # string on purpose: exercises the numeric type check

    async def test_rejects_out_of_range_threshold(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, r"\[0, 1\]"):
            await knot.process(tiles=(_PAYLOAD,), threshold=1.5)

    async def test_returns_payload_tuple(self) -> None:
        knot = self._make_knot()
        out = await knot.process(tiles=(_PAYLOAD,), threshold=0.0)
        assert isinstance(out, tuple)
        assert all(isinstance(x, WSITilePayload) for x in out)
