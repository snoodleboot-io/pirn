"""Unit tests for :class:`ClinicalNLPExtractor`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.clinical.clinical_nlp_extractor import (
    ClinicalNLPExtractor,
)
from tests.conftest import StubLLMProvider

_CFG = KnotConfig(id="x")
_PROVIDER = StubLLMProvider(["ok"])


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_provider(self) -> None:
        knot = ClinicalNLPExtractor(provider=_PROVIDER, note_text="note", _config=_CFG)
        with self.assertRaisesRegex(TypeError, "HealthLLMProvider"):
            await knot.process(provider="x", note_text="note")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the type guard

    async def test_rejects_non_string_note(self) -> None:
        knot = ClinicalNLPExtractor(provider=_PROVIDER, note_text="note", _config=_CFG)
        with self.assertRaisesRegex(TypeError, "note_text"):
            await knot.process(provider=_PROVIDER, note_text=42)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_rejects_empty_note(self) -> None:
        knot = ClinicalNLPExtractor(provider=_PROVIDER, note_text="note", _config=_CFG)
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(provider=_PROVIDER, note_text="")

    async def test_parses_json_reply_into_tuples(self) -> None:
        provider = StubLLMProvider(
            ['{"diagnoses": ["fever"], "medications": ["aspirin"], "vitals": ["T 38.5"]}']
        )
        knot = ClinicalNLPExtractor(provider=provider, note_text="note", _config=_CFG)
        out = await knot.process(provider=provider, note_text="The patient has fever.")
        assert out == {
            "diagnoses": ("fever",),
            "medications": ("aspirin",),
            "vitals": ("T 38.5",),
        }

    async def test_non_json_reply_raises_value_error(self) -> None:
        knot = ClinicalNLPExtractor(provider=_PROVIDER, note_text="note", _config=_CFG)
        with self.assertRaisesRegex(ValueError, "not valid JSON"):
            await knot.process(provider=_PROVIDER, note_text="The patient has fever.")

    async def test_non_object_json_reply_raises_value_error(self) -> None:
        provider = StubLLMProvider(["[1, 2]"])
        knot = ClinicalNLPExtractor(provider=provider, note_text="note", _config=_CFG)
        with self.assertRaisesRegex(ValueError, "JSON object"):
            await knot.process(provider=provider, note_text="The patient has fever.")
