"""Unit tests for :class:`PathologyFeatureExtractor`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping

import pytest
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_health.pathology.pathology_feature_extractor import PathologyFeatureExtractor

_CFG = KnotConfig(id="f")
_CELL_COUNTS: dict[tuple[int, int], int] = {(0, 0): 10, (0, 512): 4}
_MITOSIS_INT = 6


_MITOSIS: dict[tuple[int, int], int] = {(0, 0): 3, (0, 512): 3}


def _make_knot() -> PathologyFeatureExtractor:
    with Tapestry():
        cells = Parameter("cells", dict, default=_CELL_COUNTS, _config=KnotConfig(id="cells"))
        mitosis = Parameter("mitosis", dict, default=_MITOSIS, _config=KnotConfig(id="mitosis"))
        return PathologyFeatureExtractor(cell_counts=cells, mitosis_counts=mitosis, _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_mapping_mitosis(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(TypeError, "mitosis_counts must be a Mapping"):
            await knot.process(cell_counts=_CELL_COUNTS, mitosis_counts="bad")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the mitosis type check

    async def test_rejects_total_mitosis_count(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(TypeError, "mitosis_counts must be a Mapping"):
            await knot.process(cell_counts=_CELL_COUNTS, mitosis_counts=6)  # pyright: ignore[reportArgumentType]  # a bare total cannot be attributed to tiles

    async def test_rejects_non_mapping_cell_counts(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(TypeError, "cell_counts must be a Mapping"):
            await knot.process(cell_counts=[1], mitosis_counts=_MITOSIS)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the cell type check

    async def test_rejects_tile_without_mitosis_count(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "no mitosis count"):
            await knot.process(cell_counts=_CELL_COUNTS, mitosis_counts={(0, 0): 1})

    async def test_returns_per_tile_features(self) -> None:
        knot = _make_knot()
        out = await knot.process(cell_counts=_CELL_COUNTS, mitosis_counts=_MITOSIS)
        assert isinstance(out, Mapping)
        assert (0, 0) in out
        assert (0, 512) in out

    async def test_density_calculation(self) -> None:
        knot = _make_knot()
        out = await knot.process(cell_counts=_CELL_COUNTS, mitosis_counts=_MITOSIS)
        assert out[(0, 0)]["cell_count"] == 10
        assert out[(0, 0)]["mitosis_count"] == 3
        assert out[(0, 0)]["mitosis_density"] == pytest.approx(0.3)
        assert out[(0, 512)]["cell_count"] == 4
        assert out[(0, 512)]["mitosis_count"] == 3
        assert out[(0, 512)]["mitosis_density"] == pytest.approx(0.75)
