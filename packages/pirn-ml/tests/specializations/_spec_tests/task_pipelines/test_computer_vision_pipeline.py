"""Tests for :class:`ComputerVisionPipeline`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.task_pipelines.computer_vision_pipeline import (
    ComputerVisionPipeline,
)
from tests._stubs.recording_database_pool import (
    RecordingDatabasePool,
)
from tests._stubs.recording_image_encoder_provider import (
    RecordingImageEncoderProvider,
)


class TestConstruction(unittest.TestCase):
    def test_rejects_non_image_encoder(self) -> None:
        with Tapestry():
            with self.assertRaisesRegex(TypeError, "image_encoder"):
                ComputerVisionPipeline(
                    pool=RecordingDatabasePool(rows=[(b"img", 0)]),
                    query="SELECT 1",
                    image_column="img",
                    target_column="y",
                    image_encoder="not-an-encoder",  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the image encoder type guard
                    _config=KnotConfig(id="bad"),
                )


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_classification_report(self) -> None:
        rows = [{"img": b"image-bytes-" + str(i).encode(), "y": i % 2} for i in range(40)]
        encoder = RecordingImageEncoderProvider()
        with Tapestry() as t:
            ComputerVisionPipeline(
                pool=RecordingDatabasePool(rows=rows),
                query="SELECT img, y FROM data",
                image_column="img",
                target_column="y",
                image_encoder=encoder,
                algorithm="logistic",
                _config=KnotConfig(id="cv"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "no synthetic result is produced" in messages
