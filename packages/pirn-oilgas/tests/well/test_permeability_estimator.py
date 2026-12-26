"""Unit tests for :class:`PermeabilityEstimator`."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("lasio") is None:
    raise unittest.SkipTest("lasio not installed")

from unittest.mock import patch

import numpy as np
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_oilgas.assemblers.las_object_store_assembler import LasObjectStoreAssembler
from pirn_oilgas.types.las_file import LASFile
from pirn_oilgas.types.las_payload import LASPayload
from pirn_oilgas.well.permeability_estimator import PermeabilityEstimator

_LAS = LASPayload(
    metadata=LASFile(well_id="W", curves=("GR",)),
    data={"GR": np.zeros(10)},
)


def _fake_decode(body: bytes, well_id: str, curves: tuple, depth_unit: str) -> LASPayload:
    return LASPayload(
        metadata=LASFile(well_id=well_id, curves=curves, depth_unit=depth_unit),
        data={c: np.zeros(100, dtype=np.float64) for c in curves},
    )


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_method(self) -> None:
        k = PermeabilityEstimator.__new__(PermeabilityEstimator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaisesRegex(ValueError, "method"):
            await k.process(
                payload=_LAS,
                method="bogus",
            )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_appends_permeability_curve(self) -> None:
        with Tapestry() as t:
            body = Parameter("body", bytes, _config=KnotConfig(id="body"))
            las = LasObjectStoreAssembler(
                body=body,
                well_id="W",
                curves=("GR", "PHI_density", "SW_archie"),
                depth_unit="m",
                _config=KnotConfig(id="i"),
            )
            PermeabilityEstimator(
                payload=las,
                method="timur",
                _config=KnotConfig(id="p"),
            )
        with patch(
            "pirn_oilgas.assemblers.las_object_store_assembler.LasObjectStoreAssembler._decode",
            side_effect=_fake_decode,
        ):
            result = await t.run(RunRequest(parameters={"body": b"las-bytes"}))
        out = result.outputs["p"]
        assert isinstance(out, LASPayload)
        assert "K_timur" in out.data

    async def test_rejects_payload_without_sw_curve(self) -> None:
        k = PermeabilityEstimator.__new__(PermeabilityEstimator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        payload = LASPayload(
            metadata=LASFile(well_id="W", curves=("PHI_density",)),
            data={"PHI_density": np.full(5, 0.2)},
        )
        with self.assertRaisesRegex(ValueError, "water-saturation"):
            await k.process(payload=payload, method="timur")
