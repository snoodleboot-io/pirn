"""Unit tests for :class:`PathologyStainNormalizer`."""

from __future__ import annotations

import unittest
from typing import Any

import numpy as np
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_health.pathology.pathology_stain_normalizer import PathologyStainNormalizer

_CFG = KnotConfig(id="n")
_IMAGE_TILE: dict[str, Any] = {
    "pixel_data": [200, 150, 100],
    "width_px": 256,
    "height_px": 256,
}
_RGB_PIXELS = np.random.default_rng(0).integers(40, 230, size=(60, 3)).tolist()
_RGB_TILE: dict[str, Any] = {"pixel_data": _RGB_PIXELS}


def _make_knot() -> PathologyStainNormalizer:
    with Tapestry():
        src = Parameter("tile", dict, default=_IMAGE_TILE, _config=KnotConfig(id="tile"))
        return PathologyStainNormalizer(image_tile=src, method="macenko", _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_dict_image_tile(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(TypeError, "dict"):
            await knot.process(image_tile="not-a-dict", method="macenko")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the mapping type check

    async def test_rejects_invalid_method(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "method"):
            await knot.process(image_tile=_IMAGE_TILE, method="unknown")

    async def test_macenko_returns_normalized_pixels_and_stain_matrix(self) -> None:
        knot = _make_knot()
        out = await knot.process(image_tile=_RGB_TILE, method="macenko")
        assert isinstance(out, dict)
        assert out["method"] == "macenko"
        assert len(out["normalized_pixel_data"]) == len(_RGB_PIXELS)
        assert len(out["stain_matrix"]) == 2

    async def test_reinhard_matches_reference_statistics(self) -> None:
        knot = _make_knot()
        reference = [[120.0, 110.0, 100.0], [10.0, 10.0, 10.0]]
        out = await knot.process(
            image_tile=_RGB_TILE, method="reinhard", reference_stain_matrix=reference
        )
        normalized = np.asarray(out["normalized_pixel_data"], dtype=float)
        assert normalized.shape == (len(_RGB_PIXELS), 3)
        np.testing.assert_allclose(normalized.mean(axis=0), reference[0], atol=1.5)

    async def test_reinhard_requires_reference(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "reference_stain_matrix"):
            await knot.process(image_tile=_RGB_TILE, method="reinhard")

    async def test_vahadane_raises_not_implemented(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(NotImplementedError, "PathologyStainNormalizer"):
            await knot.process(image_tile=_RGB_TILE, method="vahadane")

    async def test_non_rgb_pixel_data_raises(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "pixel_data"):
            await knot.process(image_tile=_IMAGE_TILE, method="macenko")

    async def test_macenko_without_tissue_raises(self) -> None:
        knot = _make_knot()
        blank = {"pixel_data": [[255, 255, 255]] * 10}
        with self.assertRaisesRegex(ValueError, "tissue pixels"):
            await knot.process(image_tile=blank, method="macenko")
