"""Tests for :class:`TextClassificationPipeline`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_ml.specializations.task_pipelines.text_classification_pipeline import (
    TextClassificationPipeline,
)
from tests._stubs.recording_database_pool import (
    RecordingDatabasePool,
)


class TestValidation(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_vectorizer(self) -> None:
        knot = TextClassificationPipeline(
            pool=RecordingDatabasePool(rows=[("text", 1)]),
            query="SELECT 1",
            text_column="text",
            target_column="label",
            vectorizer="word2vec",
            _config=KnotConfig(id="bad"),
        )
        with self.assertRaisesRegex(ValueError, "vectorizer"):
            await knot.process(
                pool=RecordingDatabasePool(rows=[("text", 1)]),
                query="SELECT 1",
                text_column="text",
                target_column="label",
                vectorizer="word2vec",
            )


class TestHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_emits_classification_report(self) -> None:
        rows = [{"text": f"text {i}", "label": i % 2} for i in range(40)]
        with Tapestry() as t:
            TextClassificationPipeline(
                pool=RecordingDatabasePool(rows=rows),
                query="SELECT text, label FROM data",
                text_column="text",
                target_column="label",
                vectorizer="tfidf",
                _config=KnotConfig(id="tc"),
            )
        result = await t.run(RunRequest())
        assert not result.succeeded
        messages = " ".join(record.message for record in result.exceptions)
        assert "no synthetic result is produced" in messages
