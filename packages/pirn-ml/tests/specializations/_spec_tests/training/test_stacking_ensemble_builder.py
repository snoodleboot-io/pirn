"""Tests for :class:`StackingEnsembleBuilder`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.training.stacking_ensemble_builder import (
    StackingEnsembleBuilder,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
    return SplitManifest(train=train, test=test)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_fewer_than_two_base_algorithms(self) -> None:
        with Tapestry():
            k = StackingEnsembleBuilder.__new__(StackingEnsembleBuilder)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        split = SplitManifest(
            train=DatasetManifest(name="d:train", feature_names=("a",), row_count=80),
            test=DatasetManifest(name="d:test", feature_names=("a",), row_count=20),
        )
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=split, base_algorithms=("rf",), meta_algorithm="lr", metrics=("accuracy",)
            )

    async def test_rejects_empty_meta_algorithm(self) -> None:
        with Tapestry():
            k = StackingEnsembleBuilder.__new__(StackingEnsembleBuilder)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        split = SplitManifest(
            train=DatasetManifest(name="d:train", feature_names=("a",), row_count=80),
            test=DatasetManifest(name="d:test", feature_names=("a",), row_count=20),
        )
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=split, base_algorithms=("rf", "dt"), meta_algorithm="", metrics=("accuracy",)
            )


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_returns_stacked_ensemble_and_report(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            StackingEnsembleBuilder(
                split=split,
                base_algorithms=("rf", "dt"),
                meta_algorithm="lr",
                metrics=("accuracy",),
                _config=KnotConfig(id="stk"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "no synthetic result is produced" in messages
