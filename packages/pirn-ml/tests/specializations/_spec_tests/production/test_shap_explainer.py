"""Tests for :class:`SHAPExplainer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.production.shap_explainer import SHAPExplainer
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a", "b"), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a", "b"), row_count=20)
    return SplitManifest(train=train, test=test)


@KnotFactory.knot
async def emit_model() -> ModelManifest:
    return ModelManifest(
        model_id="m1",
        algorithm="rf",
        feature_names=("a", "b"),
        target_name="y",
    )


def _fixtures():
    train = DatasetManifest(name="d:train", feature_names=("a", "b"), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a", "b"), row_count=20)
    split = SplitManifest(train=train, test=test)
    model = ModelManifest(model_id="m1", algorithm="rf", feature_names=("a", "b"), target_name="y")
    return model, split


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_accepts_valid_inputs(self) -> None:
        """SHAPExplainer.process() with valid inputs raises NotImplementedError."""
        with Tapestry():
            k = SHAPExplainer.__new__(SHAPExplainer)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        model, split = _fixtures()
        with self.assertRaisesRegex(
            NotImplementedError, "SHAPExplainer: .*no synthetic result is produced"
        ):
            await k.process(model=model, split=split)


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_shap_values(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            model = emit_model(_config=KnotConfig(id="model"))
            SHAPExplainer(
                model=model,
                split=split,
                _config=KnotConfig(id="shap"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "SHAPExplainer: " in messages
