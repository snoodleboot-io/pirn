"""Unit tests for :class:`PetrophysicalEvaluator`."""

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
from pirn_oilgas.well.petrophysical_evaluator import PetrophysicalEvaluator


def _fake_decode(body: bytes, well_id: str, curves: tuple, depth_unit: str) -> LASPayload:
    return LASPayload(
        metadata=LASFile(well_id=well_id, curves=curves, depth_unit=depth_unit),
        data={c: np.zeros(100, dtype=np.float64) for c in curves},
    )


class TestConstruction(unittest.TestCase):
    def test_requires_payload_kwarg(self) -> None:
        with self.assertRaisesRegex(TypeError, "payload"):
            PetrophysicalEvaluator(_config=KnotConfig(id="pe"))  # pyright: ignore[reportCallIssue]  # wrong type on purpose: exercises the _config type guard


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_appends_interpreted_curves(self) -> None:
        with Tapestry() as t:
            body = Parameter("body", bytes, _config=KnotConfig(id="body"))
            las = LasObjectStoreAssembler(
                body=body,
                well_id="W",
                curves=("GR", "RHOB", "RT"),
                depth_unit="m",
                _config=KnotConfig(id="i"),
            )
            PetrophysicalEvaluator(
                payload=las,
                _config=KnotConfig(id="pe"),
            )
        with patch(
            "pirn_oilgas.assemblers.las_object_store_assembler.LasObjectStoreAssembler._decode",
            side_effect=_fake_decode,
        ):
            result = await t.run(RunRequest(parameters={"body": b"las-bytes"}))
        out = result.outputs["pe"]
        assert isinstance(out, LASPayload)
        assert "VSH" in out.data
        assert "PHIE" in out.data
        assert "SW" in out.data

    async def test_rejects_payload_without_rt(self) -> None:
        k = PetrophysicalEvaluator.__new__(PetrophysicalEvaluator)
        object.__setattr__(k, "_config", KnotConfig(id="x"))
        payload = LASPayload(
            metadata=LASFile(well_id="W", curves=("GR", "RHOB")),
            data={"GR": np.full(5, 60.0), "RHOB": np.full(5, 2.3)},
        )
        with self.assertRaisesRegex(ValueError, "RT"):
            await k.process(payload=payload)
