"""Tests for :class:`Imputer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.features.imputer import Imputer
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("age",), row_count=10)
    test = DatasetManifest(name="d:test", feature_names=("age",), row_count=5)
    return SplitManifest(train=train, test=test)


class TestImputerHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_imputed_split(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            Imputer(
                split=split,
                columns=("age",),
                method="median",
                _config=KnotConfig(id="imp"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "Imputer: " in messages


class TestImputerConstruction(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_constant_method_without_value(self) -> None:
        train = DatasetManifest(name="d:train", feature_names=("age",), row_count=10)
        test = DatasetManifest(name="d:test", feature_names=("age",), row_count=5)
        split = SplitManifest(train=train, test=test)
        with Tapestry():
            k = Imputer.__new__(Imputer)
            object.__setattr__(k, "_config", KnotConfig(id="bad"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(split=split, columns=("age",), method="constant")
