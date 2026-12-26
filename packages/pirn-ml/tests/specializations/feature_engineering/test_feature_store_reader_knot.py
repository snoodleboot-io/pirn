"""Unit tests for :class:`FeatureStoreReaderKnot`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.feature_store_provider import FeatureStoreProvider
from pirn_ml.specializations.feature_engineering.feature_store_reader_knot import (
    FeatureStoreReaderKnot,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


class _StubStore(FeatureStoreProvider):
    async def get_features(self, entity_keys, feature_names):
        return [dict.fromkeys(feature_names, 0.0) for _ in entity_keys]

    async def write_features(self, features) -> int:
        return 0

    async def close(self) -> None:
        pass


class _SplitSource(Knot):
    def __init__(self, *, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(_config=_config, **kwargs)

    async def process(self, **_: Any) -> SplitManifest:
        ds = DatasetManifest(name="ds", feature_names=("x",), row_count=5)
        return SplitManifest(train=ds, test=ds)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_extends_feature_names(self) -> None:
        with Tapestry() as t:
            src = _SplitSource(_config=KnotConfig(id="src"))
            FeatureStoreReaderKnot(
                split=src,
                feature_store=_StubStore(),
                entity_keys=["id"],
                feature_names=["f1", "f2"],
                _config=KnotConfig(id="fsr"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert (
            "FeatureStoreReaderKnot: " in messages and "no synthetic result is produced" in messages
        )
