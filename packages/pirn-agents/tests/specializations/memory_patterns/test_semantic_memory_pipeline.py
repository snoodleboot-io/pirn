"""Tests for :class:`SemanticMemoryPipeline`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.memory.patterns.semantic_memory_pipeline import (
    SemanticMemoryPipeline,
)
from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.specializations.conftest import StubLLMProvider


class RecordingMemoryStore(MemoryStore):
    def __init__(self) -> None:
        self.writes: dict[str, Mapping[str, Any]] = {}

    async def store(self, key: str, value: Mapping[str, Any]) -> None:
        self.writes[key] = dict(value)

    async def retrieve(self, key: str) -> Mapping[str, Any] | None:
        return self.writes.get(key)

    async def search(self, query: str, *, top_k: int = 10) -> Sequence[Mapping[str, Any]]:
        return []

    async def forget(self, key: str) -> None:
        self.writes.pop(key, None)

    async def close(self) -> None:
        return None


def _make_knot(store: RecordingMemoryStore, llm: StubLLMProvider) -> SemanticMemoryPipeline:
    with Tapestry():
        return SemanticMemoryPipeline(
            messages=ConversationPayload(),
            llm=llm,
            store=store,
            _config=KnotConfig(id="sem"),
        )


class TestSemanticMemoryPipelineProcess(unittest.IsolatedAsyncioTestCase):
    async def test_extracts_facts_and_returns_count(self) -> None:
        store = RecordingMemoryStore()
        llm = StubLLMProvider(["- water freezes at 0C\n- water boils at 100C\n- ice floats"])
        with Tapestry() as t:
            SemanticMemoryPipeline(
                messages=ConversationPayload(
                    (AgentMessage(role="user", content="give physics facts"),)
                ),
                llm=llm,
                store=store,
                _config=KnotConfig(id="sem"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        count = result.outputs["sem"]
        assert count == 3
        assert len(store.writes) == 3
        for key, payload in store.writes.items():
            assert key.startswith("semantic:")
            assert isinstance(payload["fact"], str)

    async def test_rejects_non_llm_provider(self) -> None:
        store = RecordingMemoryStore()
        k = _make_knot(store, StubLLMProvider([]))
        with self.assertRaises(TypeError):
            await k.process(
                messages=ConversationPayload(),
                llm="bad",  # pyright: ignore[reportArgumentType]  # string instead of LLM provider: constructor must reject
                store=store,
            )

    async def test_rejects_empty_extraction_prompt(self) -> None:
        store = RecordingMemoryStore()
        k = _make_knot(store, StubLLMProvider([]))
        with self.assertRaises(ValueError):
            await k.process(
                messages=ConversationPayload(),
                llm=StubLLMProvider([]),
                store=store,
                fact_extraction_prompt="",
            )
