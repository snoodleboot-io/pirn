"""Tests for :class:`ImageEncoderExtractor`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_ml.specializations.feature_engineering.image_encoder_extractor import (
    ImageEncoderExtractor,
)
from pirn_ml.types.dataset_manifest import DatasetManifest
from pirn_ml.types.split_manifest import SplitManifest
from tests._stubs.recording_image_encoder_provider import (
    RecordingImageEncoderProvider,
)


def _split_fixture() -> SplitManifest:
    train = DatasetManifest(name="d:train", feature_names=("img",), row_count=80)
    test = DatasetManifest(name="d:test", feature_names=("img",), row_count=20)
    return SplitManifest(train=train, test=test)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_image_column(self) -> None:
        with Tapestry():
            k = ImageEncoderExtractor.__new__(ImageEncoderExtractor)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=_split_fixture(),
                image_column="",
                image_encoder=RecordingImageEncoderProvider(),
            )

    async def test_rejects_non_provider(self) -> None:
        with Tapestry():
            k = ImageEncoderExtractor.__new__(ImageEncoderExtractor)
            object.__setattr__(k, "_config", KnotConfig(id="x"))
        with self.assertRaises((TypeError, ValueError)):
            await k.process(
                split=_split_fixture(),
                image_column="img",
                image_encoder="not-a-provider",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the image encoder type guard
            )
