"""Tests for :class:`SessionSummarizer`."""

from __future__ import annotations

import unittest

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_agents.memory.patterns.session_summarizer import (
    SessionSummarizer,
)
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.specializations.conftest import StubLLMProvider


def make_messages(count: int, words_each: int = 10) -> list[AgentMessage]:
    return [
        AgentMessage(
            role="user" if i % 2 == 0 else "assistant",
            content=(" ".join(["word"] * words_each)),
        )
        for i in range(count)
    ]


def _make_knot() -> SessionSummarizer:
    with Tapestry():
        return SessionSummarizer(
            messages=ConversationPayload(),
            llm=StubLLMProvider(["summary"]),
            _config=KnotConfig(id="summ"),
        )


class TestSessionSummarizerProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_messages_unchanged_when_under_threshold(self) -> None:
        k = _make_knot()
        messages = make_messages(2, words_each=5)
        llm = StubLLMProvider(["summary"])
        result = await k.process(
            messages=ConversationPayload(messages), llm=llm, token_threshold=1000
        )
        assert isinstance(result, ConversationPayload)
        assert list(result.data) == messages
        assert llm.calls == []

    async def test_compresses_long_history(self) -> None:
        k = _make_knot()
        messages = make_messages(20, words_each=10)
        llm = StubLLMProvider(["Condensed summary of the conversation."])
        result = await k.process(
            messages=ConversationPayload(messages), llm=llm, token_threshold=50
        )
        assert isinstance(result, ConversationPayload)
        assert len(result.data) == 2
        assert result.data[0].role == "system"
        assert "[Summary]" in result.data[0].content
        assert "Condensed summary" in result.data[0].content
        assert result.data[1] == messages[-1]
        assert len(llm.calls) == 1

    async def test_summary_message_retains_last_user_message(self) -> None:
        k = _make_knot()
        messages = [
            AgentMessage(role="user", content="word " * 100),
            AgentMessage(role="assistant", content="word " * 100),
            AgentMessage(role="user", content="final question"),
        ]
        llm = StubLLMProvider(["Brief summary."])
        result = await k.process(
            messages=ConversationPayload(messages), llm=llm, token_threshold=10
        )
        assert result.data[-1].content == "final question"

    async def test_rejects_non_llm_provider(self) -> None:
        k = _make_knot()
        result = await k({"messages": ConversationPayload(), "llm": "bad", "token_threshold": 1000})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_rejects_zero_token_threshold(self) -> None:
        k = _make_knot()
        llm = StubLLMProvider(["summary"])
        with self.assertRaises(ValueError):
            await k.process(messages=ConversationPayload(), llm=llm, token_threshold=0)
