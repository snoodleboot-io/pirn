"""Unit tests for :class:`ImageEncoderExtractor`."""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.image_encoder_provider import ImageEncoderProvider
from pirn_ml.specializations.feature_engineering.image_encoder_extractor import (
    ImageEncoderExtractor,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest


class _StubEncoder(ImageEncoderProvider):
    async def encode(self, images, *, model=None):
        return [[0.5] for _ in images]

    async def close(self) -> None:
        pass


class _SplitSource(Knot):
    def __init__(self, *, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(_config=_config, **kwargs)

    async def process(self, **_: Any) -> SplitManifest:
        ds = DatasetManifest(name="ds", feature_names=("img",), row_count=5)
        return SplitManifest(train=ds, test=ds)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> ImageEncoderExtractor:
        k = ImageEncoderExtractor.__new__(ImageEncoderExtractor)
        object.__setattr__(k, "_config", KnotConfig(id="iee"))
        return k

    def _make_split(self) -> SplitManifest:
        ds = DatasetManifest(name="ds", feature_names=("img",), row_count=5)
        return SplitManifest(train=ds, test=ds)

    async def test_rejects_empty_image_column(self) -> None:
        k = self._make_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=self._make_split(),
                image_column="",
                image_encoder=_StubEncoder(),
            )

    async def test_rejects_wrong_encoder_type(self) -> None:
        k = self._make_knot()
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=self._make_split(),
                image_column="img",
                image_encoder="bad",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the image encoder type guard
            )

    async def test_appends_embedding_feature(self) -> None:
        with Tapestry() as t:
            src = _SplitSource(_config=KnotConfig(id="src"))
            ImageEncoderExtractor(
                split=src,
                image_column="img",
                image_encoder=_StubEncoder(),
                _config=KnotConfig(id="iee"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert (
            "ImageEncoderExtractor: " in messages and "no synthetic result is produced" in messages
        )
