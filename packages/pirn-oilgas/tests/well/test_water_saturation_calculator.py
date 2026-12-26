"""Unit tests for :class:`WaterSaturationCalculator`."""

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
from pirn_oilgas.well.water_saturation_calculator import WaterSaturationCalculator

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
        k = WaterSaturationCalculator.__new__(WaterSaturationCalculator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaisesRegex(ValueError, "method"):
            await k.process(
                payload=_LAS,
                method="bogus",
                rw=0.05,
            )

    async def test_rejects_non_positive_rw(self) -> None:
        k = WaterSaturationCalculator.__new__(WaterSaturationCalculator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaisesRegex(ValueError, "rw"):
            await k.process(
                payload=_LAS,
                method="archie",
                rw=0.0,
            )


class TestUnimplementedMethods(unittest.IsolatedAsyncioTestCase):
    async def test_indonesia_and_waxman_smits_raise_instead_of_using_archie(self) -> None:
        k = WaterSaturationCalculator.__new__(WaterSaturationCalculator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        for method in ("indonesia", "waxman_smits"):
            with self.assertRaisesRegex(NotImplementedError, "WaterSaturationCalculator"):
                await k.process(payload=_LAS, method=method, rw=0.05)

    async def test_simandoux_requires_vsh_curve(self) -> None:
        k = WaterSaturationCalculator.__new__(WaterSaturationCalculator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        payload = LASPayload(
            metadata=LASFile(well_id="W", curves=("PHI_density", "RT")),
            data={"PHI_density": np.full(5, 0.2), "RT": np.full(5, 20.0)},
        )
        with self.assertRaisesRegex(ValueError, "VSH"):
            await k.process(payload=payload, method="simandoux", rw=0.05, shale_resistivity=4.0)

    async def test_simandoux_requires_shale_resistivity(self) -> None:
        k = WaterSaturationCalculator.__new__(WaterSaturationCalculator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        payload = LASPayload(
            metadata=LASFile(well_id="W", curves=("PHI_density", "RT", "VSH")),
            data={
                "PHI_density": np.full(3, 0.2),
                "RT": np.full(3, 20.0),
                "VSH": np.full(3, 0.1),
            },
        )
        with self.assertRaisesRegex(ValueError, "shale_resistivity"):
            await k.process(payload=payload, method="simandoux", rw=0.05)
        out = await k.process(payload=payload, method="simandoux", rw=0.05, shale_resistivity=4.0)
        assert "SW_simandoux" in out.data


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_appends_sw_curve(self) -> None:
        with Tapestry() as t:
            body = Parameter("body", bytes, _config=KnotConfig(id="body"))
            las = LasObjectStoreAssembler(
                body=body,
                well_id="W",
                curves=("GR", "RHOB", "NPHI", "RT"),
                depth_unit="m",
                _config=KnotConfig(id="i"),
            )
            WaterSaturationCalculator(
                payload=las,
                method="archie",
                rw=0.05,
                _config=KnotConfig(id="sw"),
            )
        with patch(
            "pirn_oilgas.assemblers.las_object_store_assembler.LasObjectStoreAssembler._decode",
            side_effect=_fake_decode,
        ):
            result = await t.run(RunRequest(parameters={"body": b"las-bytes"}))
        out = result.outputs["sw"]
        assert isinstance(out, LASPayload)
        assert "SW_archie" in out.data
