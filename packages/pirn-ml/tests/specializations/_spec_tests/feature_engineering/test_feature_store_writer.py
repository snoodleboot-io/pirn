"""Tests for :class:`FeatureStoreWriter`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.feature_engineering.feature_store_writer import (
    FeatureStoreWriter,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest
from tests._stubs.recording_feature_store_provider import (
    RecordingFeatureStoreProvider,
)


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("a",), target_name="y", row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("a",), target_name="y", row_count=20)
    return SplitManifest(train=train, test=test)


class TestConstruction(unittest.IsolatedAsyncioTestCase):
    def _make_split(self) -> SplitManifest:
        train = DatasetManifest(name="d:train", feature_names=("a",), target_name="y", row_count=80)
        test = DatasetManifest(name="d:test", feature_names=("a",), target_name="y", row_count=20)
        return SplitManifest(train=train, test=test)

    async def test_rejects_non_provider(self) -> None:
        with Tapestry():
            k = FeatureStoreWriter.__new__(FeatureStoreWriter)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=self._make_split(),
                feature_store="not-a-store",
            )

    async def test_rejects_non_knot_split(self) -> None:
        with Tapestry():
            k = FeatureStoreWriter.__new__(FeatureStoreWriter)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split="not-a-split",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the split type guard
                feature_store=RecordingFeatureStoreProvider(),
            )


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_writes_partition_metadata(self) -> None:
        store = RecordingFeatureStoreProvider()
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            FeatureStoreWriter(
                split=split,
                feature_store=store,
                _config=KnotConfig(id="fsw"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        written = result.outputs["fsw"]
        assert isinstance(written, int)
        assert written == 2  # train + test partitions
        assert len(store.written) == 2
