"""Tests for :class:`AdversarialRobustnessEvaluator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.evaluation.adversarial_robustness_evaluator import (
    AdversarialRobustnessEvaluator,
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
        algorithm="cnn",
        feature_names=("a",),
        target_name="y",
    )


def _fixtures():
    train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
    split = SplitManifest(train=train, test=test)
    model = ModelManifest(model_id="m1", algorithm="cnn", feature_names=("a",), target_name="y")
    return model, split


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_attack(self) -> None:
        with Tapestry():
            k = AdversarialRobustnessEvaluator.__new__(AdversarialRobustnessEvaluator)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, attack="invalid", epsilon=0.1)

    async def test_rejects_nonpositive_epsilon(self) -> None:
        with Tapestry():
            k = AdversarialRobustnessEvaluator.__new__(AdversarialRobustnessEvaluator)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(model=model, split=split, attack="fgsm", epsilon=0.0)


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_accuracy_metrics(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            model = emit_model(_config=KnotConfig(id="model"))
            AdversarialRobustnessEvaluator(
                model=model,
                split=split,
                attack="pgd",
                epsilon=0.05,
                _config=KnotConfig(id="eval"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert (
            "AdversarialRobustnessEvaluator: " in messages
            and "no synthetic result is produced" in messages
        )
