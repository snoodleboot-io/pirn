"""Tests for :class:`PredictionIntervalEstimator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.evaluation.prediction_interval_estimator import (
    PredictionIntervalEstimator,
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
    return ModelManifest(
        model_id="m1",
        algorithm="rf",
        feature_names=("a",),
        target_name="y",
    )


def _fixtures():
    train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
    split = SplitManifest(train=train, test=test)
    model = ModelManifest(model_id="m1", algorithm="rf", feature_names=("a",), target_name="y")
    return model, split


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_coverage_zero(self) -> None:
        with Tapestry():
            k = PredictionIntervalEstimator.__new__(PredictionIntervalEstimator)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, coverage=0.0)

    async def test_rejects_coverage_one(self) -> None:
        with Tapestry():
            k = PredictionIntervalEstimator.__new__(PredictionIntervalEstimator)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, coverage=1.0)

    async def test_rejects_non_numeric_coverage(self) -> None:
        with Tapestry():
            k = PredictionIntervalEstimator.__new__(PredictionIntervalEstimator)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, coverage="high")  # pyright: ignore[reportArgumentType]  # non-numeric coverage on purpose: exercises the numeric guard


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_interval_metrics(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            model = emit_model(_config=KnotConfig(id="model"))
            PredictionIntervalEstimator(
                model=model,
                split=split,
                coverage=0.9,
                _config=KnotConfig(id="pie"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert (
            "PredictionIntervalEstimator: " in messages
            and "no synthetic result is produced" in messages
        )
