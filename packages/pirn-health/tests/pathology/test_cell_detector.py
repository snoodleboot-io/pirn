"""Unit tests for :class:`CellDetector`."""

from __future__ import annotations

import unittest

import numpy as np
from pirn.core.knot_config import KnotConfig

from pirn_health.pathology.cell_detector import CellDetector
from pirn_health.types.wsi_tile import WSITile
from pirn_health.types.wsi_tile_payload import WSITilePayload

_CFG = KnotConfig(id="d")
_TILE = WSITile(slide_id="S", tile_x=0, tile_y=0, level=0, width=512, height=512)
_PAYLOAD = WSITilePayload(metadata=_TILE, data=np.zeros((512, 512, 3), dtype=np.uint8))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> CellDetector:
        return CellDetector(tiles=(_PAYLOAD,), model_name="stardist", _config=_CFG)

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "tiles"):
            await knot.process(tiles=42, model_name="stardist")  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_payload(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "WSITilePayload"):
            await knot.process(tiles=[_TILE], model_name="stardist")  # pyright: ignore[reportArgumentType]  # wrong payload type on purpose: decoder must reject it

    async def test_rejects_empty_model(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(tiles=(_PAYLOAD,), model_name="")

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "CellDetector"):
            await knot.process(tiles=(_PAYLOAD,), model_name="stardist")
