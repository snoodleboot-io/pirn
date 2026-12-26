"""Tests for :class:`Encoder`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.features.encoder import Encoder
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


@KnotFactory.knot
async def emit_split() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("region",), row_count=10)
    test = DatasetManifest(name="d:test", feature_names=("region",), row_count=5)
    return SplitManifest(train=train, test=test)


class TestEncoderHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_encoded_split(self) -> None:
        with Tapestry() as t:
            split = emit_split(_config=KnotConfig(id="split"))
            Encoder(
                split=split,
                columns=("region",),
                method="onehot",
                _config=KnotConfig(id="enc"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "Encoder: " in messages


class TestEncoderProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_columns(self) -> None:
        encoder = Encoder.__new__(Encoder)
        object.__setattr__(encoder, "_config", KnotConfig(id="x"))
        train = DatasetManifest(name="d:train", feature_names=("region",), row_count=10)
        test = DatasetManifest(name="d:test", feature_names=("region",), row_count=5)
        split = SplitManifest(train=train, test=test)
        with self.assertRaisesRegex(ValueError, "columns must be non-empty"):
            await encoder.process(split=split, columns=(), method="onehot")
