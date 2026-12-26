"""Tests for :class:`ModelSerializer`."""

from __future__ import annotations

import json
import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.deployment.model_serializer import ModelSerializer
from pirn_ml.types.model_manifest import ModelManifest


@KnotFactory.knot
async def emit_model() -> ModelManifest:
    return ModelManifest(
        model_id="m1",
        algorithm="rf",
        hyperparameters={"n_estimators": 50},
        feature_names=("a",),
        target_name="y",
    )


def _make_model() -> ModelManifest:
    return ModelManifest(
        model_id="m1",
        algorithm="rf",
        hyperparameters={"n_estimators": 50},
        feature_names=("a",),
        target_name="y",
    )


class TestModelSerializerHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_json_bytes(self) -> None:
        with Tapestry() as t:
            model = emit_model(_config=KnotConfig(id="model"))
            ModelSerializer(
                model=model,
                format="json",
                _config=KnotConfig(id="ser"),
            )
        result = await t.run(RunRequest())
        out: bytes = result.outputs["ser"]
        assert isinstance(out, bytes)
        decoded = json.loads(out.decode("utf-8"))
        assert decoded["model_id"] == "m1"
        assert decoded["format"] == "json"


class TestModelSerializerProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> ModelSerializer:
        with Tapestry():
            ser = ModelSerializer.__new__(ModelSerializer)
            object.__setattr__(ser, "_config", KnotConfig(id="x"))
        return ser

    async def test_rejects_unknown_format(self) -> None:
        ser = self._make_knot()
        with self.assertRaises((TypeError, ValueError)):
            await ser.process(model=_make_model(), format="bogus")

    async def test_artifact_formats_raise_not_implemented(self) -> None:
        ser = self._make_knot()
        for fmt in ("joblib", "pickle", "onnx", "xgboost-json", "pytorch"):
            with self.assertRaisesRegex(NotImplementedError, "ModelSerializer: format"):
                await ser.process(model=_make_model(), format=fmt)
