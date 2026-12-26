"""Tests for :class:`CalibrationFitter`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.evaluation.calibration_fitter import (
    CalibrationFitter,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
    return SplitManifest(train=train, test=test)


@KnotFactory.knot
async def emit_model() -> ModelManifest:
    return ModelManifest(model_id="m1", algorithm="logistic", feature_names=("a",))


def _make_knot() -> CalibrationFitter:
    with Tapestry():
        split = emit_split(_config=KnotConfig(id="split"))
        model = emit_model(_config=KnotConfig(id="model"))
        return CalibrationFitter(
            model=model,
            split=split,
            _config=KnotConfig(id="cal"),
        )


class TestConstruction(unittest.TestCase):
    def test_rejects_non_knot_model(self) -> None:
        with Tapestry():
            split = emit_split(_config=KnotConfig(id="split"))
            with self.assertRaises(TypeError):
                CalibrationFitter(
                    model="bad",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the model type guard
                    split=split,
                    _config=KnotConfig(id="bad"),
                )


class TestValidation(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_method(self) -> None:
        k = _make_knot()
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
        model = ModelManifest(model_id="m1", algorithm="logistic", feature_names=("a",))
        split = SplitManifest(train=train, test=test)
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, method="sigmoid")


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_returns_calibrated_trained_model(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            model = emit_model(_config=KnotConfig(id="model"))
            CalibrationFitter(
                model=model,
                split=split,
                method="platt",
                _config=KnotConfig(id="cal"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        calibrated: ModelManifest = result.outputs["cal"]
        assert isinstance(calibrated, ModelManifest)
        assert calibrated.algorithm == "calibrated_platt"
        assert calibrated.hyperparameters["base_model_id"] == "m1"
