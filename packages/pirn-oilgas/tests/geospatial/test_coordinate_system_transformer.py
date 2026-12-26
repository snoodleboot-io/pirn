"""Unit tests for :class:`CoordinateSystemTransformer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_oilgas.geospatial.coordinate_system_transformer import (
    CoordinateSystemTransformer,
)

_LOC = {"well_id": "W", "x": 100.0, "y": 200.0, "crs": "EPSG:4326"}


def _make_knot(target_crs: str = "EPSG:32613") -> CoordinateSystemTransformer:
    with Tapestry():
        loc = Parameter("loc", dict, default={}, _config=KnotConfig(id="loc"))
        return CoordinateSystemTransformer(
            location=loc,
            target_crs=target_crs,
            _config=KnotConfig(id="cst"),
        )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_target_crs(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "target_crs"):
            await knot.process(location=_LOC, target_crs="")

    async def test_raises_not_implemented(self) -> None:
        knot = _make_knot(target_crs="EPSG:32613")
        with self.assertRaisesRegex(NotImplementedError, "CoordinateSystemTransformer"):
            await knot.process(location=_LOC, target_crs="EPSG:32613")
