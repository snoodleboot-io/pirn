"""Unit tests for :class:`EpisodicEpisodeWriter`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from typing import Any

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_agents.memory.patterns.episodic_episode_writer import (
    EpisodicEpisodeWriter,
)
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.specializations.conftest import StubMemoryStore


class _TrackingStore(StubMemoryStore):
    def __init__(self):
        super().__init__(hits=[])
        self.stored: dict[str, Any] = {}

    async def store(self, key: str, value: Mapping[str, Any]) -> None:
        self.stored[key] = dict(value)


def _msg(content: str, role: str = "user") -> AgentMessage:
    return AgentMessage(role=role, content=content)


def _make_knot() -> EpisodicEpisodeWriter:
    with Tapestry():
        return EpisodicEpisodeWriter(
            messages=ConversationPayload(),
            session_id="s0",
            store=_TrackingStore(),
            _config=KnotConfig(id="eew"),
        )


class TestEpisodicEpisodeWriterProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_key_with_session_id(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        key = await k.process(
            messages=ConversationPayload([_msg("hello")]), session_id="sess-1", store=store
        )
        assert "sess-1" in key
        assert key.startswith("episode:")

    async def test_stores_payload_with_messages(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        msgs = [_msg("a"), _msg("b", role="assistant")]
        key = await k.process(messages=ConversationPayload(msgs), session_id="sess-2", store=store)
        assert key in store.stored
        assert len(store.stored[key]["messages"]) == 2

    async def test_rejects_non_agent_message(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        with self.assertRaises(TypeError):
            await k.process(messages=["not-a-message"], session_id="s", store=store)  # pyright: ignore[reportArgumentType]  # strings instead of messages: exercises the element type check

    async def test_rejects_non_memory_store(self) -> None:
        k = _make_knot()
        result = await k({"messages": ConversationPayload(), "session_id": "s", "store": "bad"})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_rejects_empty_session_id(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        with self.assertRaises(ValueError):
            await k.process(messages=ConversationPayload(), session_id="", store=store)
