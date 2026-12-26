"""Unit tests for :class:`AblationStudyPipeline`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_ml.specializations.experiments.ablation_study_pipeline import (
    AblationStudyPipeline,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


class _KnotStub(Knot):
    def __init__(self, *, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(_config=_config, **kwargs)

    async def process(self, **_: Any) -> None:
        return None


class TestConstruction(unittest.TestCase):
    def test_valid_construction(self) -> None:
        with Tapestry() as t:
            AblationStudyPipeline(
                split=_KnotStub(_config=KnotConfig(id="s")),
                algorithm="logistic",
                feature_groups={"g1": ["a", "b"]},
                metrics=["accuracy"],
                _config=KnotConfig(id="asp"),
            )
        self.assertIsNotNone(t._store.get("asp"))


class TestProcessValidation(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> AblationStudyPipeline:
        with Tapestry():
            return AblationStudyPipeline(
                split=_KnotStub(_config=KnotConfig(id="s")),
                algorithm="logistic",
                feature_groups={"g1": ["a"]},
                metrics=["accuracy"],
                _config=KnotConfig(id="asp"),
            )

    async def test_rejects_empty_algorithm(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(ValueError):
            await knot.process(
                split=object(),  # pyright: ignore[reportArgumentType]  # object() on purpose: exercises the split type guard
                algorithm="",
                feature_groups={"g1": ["a"]},
                metrics=["accuracy"],
            )

    async def test_rejects_empty_feature_groups(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(ValueError):
            await knot.process(
                split=object(),  # pyright: ignore[reportArgumentType]  # object() on purpose: exercises the split type guard
                algorithm="logistic",
                feature_groups={},
                metrics=["accuracy"],
            )

    async def test_rejects_reserved_full_key(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(ValueError):
            await knot.process(
                split=object(),  # pyright: ignore[reportArgumentType]  # object() on purpose: exercises the split type guard
                algorithm="logistic",
                feature_groups={"full": ["a"]},
                metrics=["accuracy"],
            )

    async def test_rejects_empty_metrics(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(ValueError):
            await knot.process(
                split=object(),  # pyright: ignore[reportArgumentType]  # object() on purpose: exercises the split type guard
                algorithm="logistic",
                feature_groups={"g1": ["a"]},
                metrics=[],
            )

    def test_leave_out_arm_split_drops_the_group_columns(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("a", "b", "c"), row_count=8)
        test = DatasetManifest(name="d:test", feature_names=("a", "b", "c"), row_count=2)
        arm = AblationStudyPipeline._without_columns(  # pyright: ignore[reportPrivateUsage]  # exercises the per-arm feature mask directly
            SplitManifest(train=train, test=test), ("b",)
        )
        assert arm.train.feature_names == ("a", "c")
        assert arm.test.feature_names == ("a", "c")
        assert arm.train.row_count == 8

    async def test_rejects_group_column_that_is_not_a_feature(self) -> None:
        knot = self._make_knot()
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=8)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=2)
        with self.assertRaisesRegex(ValueError, "not features of the train partition"):
            await knot.process(
                split=SplitManifest(train=train, test=test),
                algorithm="logistic",
                feature_groups={"g1": ["zzz"]},
                metrics=["accuracy"],
            )
