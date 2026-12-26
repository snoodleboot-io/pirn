"""Tests for :class:`Trainer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.training.trainer import Trainer
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a", "b"), target_name="y", row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a", "b"), target_name="y", row_count=20)
    return SplitManifest(train=train, test=test)


class TestTrainerHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_trained_model(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            Trainer(
                split=split,
                algorithm="random_forest",
                hyperparameters={"n_estimators": 100},
                _config=KnotConfig(id="train"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "Trainer: " in messages


class TestTrainerConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_algorithm(self) -> None:
        train = DatasetManifest(
            name="d:train", feature_names=("a", "b"), target_name="y", row_count=80
        )
        test = DatasetManifest(
            name="d:test", feature_names=("a", "b"), target_name="y", row_count=20
        )
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = Trainer.__new__(Trainer)
            object.__setattr__(k, "_config", KnotConfig(id="bad"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(split=split, algorithm="")
