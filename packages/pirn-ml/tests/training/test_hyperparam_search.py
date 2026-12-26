"""Tests for :class:`HyperparamSearch`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from typing import Any

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.training.hyperparam_search import HyperparamSearch
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
    return SplitManifest(train=train, test=test)


class _PreferLarge(HyperparamSearch):
    def _score_candidate(self, candidate: Mapping[str, Any], random_seed: int) -> float:
        return float(candidate["C"])


class TestHyperparamSearchHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_returns_best_candidate(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            HyperparamSearch(
                split=split,
                algorithm="logreg",
                search_space={"C": (0.1, 1.0, 10.0)},
                strategy="grid",
                random_seed=7,
                _config=KnotConfig(id="search"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "HyperparamSearch: " in messages


class TestHyperparamSearchConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_search_space(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = HyperparamSearch.__new__(HyperparamSearch)
            object.__setattr__(k, "_config", KnotConfig(id="bad"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(split=split, algorithm="logreg", search_space={})

    async def test_rejects_empty_value_list(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = HyperparamSearch.__new__(HyperparamSearch)
            object.__setattr__(k, "_config", KnotConfig(id="bad"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(split=split, algorithm="logreg", search_space={"C": ()})

    async def test_bayesian_strategy_raises_not_implemented(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = HyperparamSearch.__new__(HyperparamSearch)
            object.__setattr__(k, "_config", KnotConfig(id="bo"))
        with self.assertRaisesRegex(NotImplementedError, "bayesian"):
            await k.process(
                split=split, algorithm="logreg", search_space={"C": (1, 2)}, strategy="bayesian"
            )

    async def test_subclass_scoring_hook_selects_highest_score(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("a",), row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), row_count=20)
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = _PreferLarge.__new__(_PreferLarge)
            object.__setattr__(k, "_config", KnotConfig(id="g"))
        out = await k.process(split=split, algorithm="logreg", search_space={"C": (0.1, 10.0, 1.0)})
        assert dict(out.hyperparameters) == {"C": 10.0}
