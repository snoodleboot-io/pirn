"""Tests for :class:`ConversationMemoryPruner`."""

from __future__ import annotations

import random
import unittest

from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_agents.specializations.conversation.conversation_memory_pruner import (
    ConversationMemoryPruner,
)
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


def _make_message(role: str, content: str) -> AgentMessage:
    return AgentMessage(role=role, content=content)


def _make_knot() -> ConversationMemoryPruner:
    with Tapestry():
        return ConversationMemoryPruner(
            messages=ConversationPayload(),
            token_budget=1000,
            _config=KnotConfig(id="cmp"),
        )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_unchanged_when_within_budget(self) -> None:
        k = _make_knot()
        messages = [
            _make_message("user", "hi"),
            _make_message("assistant", "hello"),
        ]
        result = await k.process(messages=ConversationPayload(messages), token_budget=1000)
        assert isinstance(result, ConversationPayload)
        assert len(result.data) == 2

    async def test_prunes_oldest_non_system_messages(self) -> None:
        k = _make_knot()
        messages = [
            _make_message("system", "You are helpful."),
            _make_message("user", "a" * 50),
            _make_message("assistant", "b" * 50),
            _make_message("user", "c" * 50),
        ]
        result = await k.process(messages=ConversationPayload(messages), token_budget=120)
        roles = [m.role for m in result.data]
        assert "system" in roles

    async def test_preserves_system_message(self) -> None:
        k = _make_knot()
        messages = [
            _make_message("system", "s" * 10),
            _make_message("user", "u" * 200),
        ]
        result = await k.process(messages=ConversationPayload(messages), token_budget=15)
        assert len(result.data) == 1
        assert result.data[0].role == "system"

    async def test_drops_exactly_the_oldest_turns_needed_and_keeps_order(self) -> None:
        k = _make_knot()
        messages = [
            _make_message("user", "a" * 50),
            _make_message("system", "s" * 10),
            _make_message("assistant", "b" * 50),
            _make_message("user", "c" * 50),
        ]
        result = await k.process(messages=ConversationPayload(messages), token_budget=110)
        assert [m.content[0] for m in result.data] == ["s", "b", "c"]

    async def test_an_all_system_history_over_budget_is_returned_unpruned(self) -> None:
        k = _make_knot()
        messages = [_make_message("system", "s" * 40), _make_message("system", "t" * 40)]
        result = await k.process(messages=ConversationPayload(messages), token_budget=10)
        assert list(result.data) == messages

    async def test_rejects_zero_token_budget(self) -> None:
        k = _make_knot()
        with self.assertRaisesRegex(ValueError, "token_budget must be a positive int"):
            await k.process(messages=ConversationPayload(), token_budget=0)

    async def test_rejects_non_agent_message_element(self) -> None:
        k = _make_knot()
        with self.assertRaises(TypeError):
            await k.process(messages=["not-a-message"], token_budget=1000)  # pyright: ignore[reportArgumentType]  # strings instead of messages: exercises the element type check


class TestSinglePassMatchesRepeatedOldestRemoval(unittest.IsolatedAsyncioTestCase):
    """PIR-904: the single pass must drop exactly what "pop the oldest non-system" did."""

    @staticmethod
    def _reference(messages: list[AgentMessage], budget: int) -> list[AgentMessage]:
        result = list(messages)
        total = sum(len(m.content) for m in result)
        while total > budget:
            index = next((i for i, m in enumerate(result) if m.role != "system"), None)
            if index is None:
                break
            total -= len(result.pop(index).content)
        return result

    async def test_randomised_histories_prune_identically(self) -> None:
        rng = random.Random(904)
        knot = _make_knot()
        for _ in range(300):
            messages = [
                _make_message(
                    rng.choice(["system", "system", "user", "assistant", "tool"]),
                    "x" * rng.randint(0, 20),
                )
                for _ in range(rng.randint(0, 40))
            ]
            budget = rng.randint(1, 300)
            result = await knot.process(messages=ConversationPayload(messages), token_budget=budget)
            expected = self._reference(messages, budget)
            assert list(result.data) == expected
            assert result.metadata.truncated == (len(expected) < len(messages))

    async def test_many_leading_system_messages_are_handled(self) -> None:
        knot = _make_knot()
        messages = [_make_message("system", "s") for _ in range(2000)] + [
            _make_message("user", "u" * 10) for _ in range(50)
        ]
        result = await knot.process(messages=ConversationPayload(messages), token_budget=2100)
        assert list(result.data) == self._reference(messages, 2100)


class TestPrunerDoesNotRescan(unittest.IsolatedAsyncioTestCase):
    """PIR-904: leading system messages must not be rescanned for every removal."""

    async def test_reads_each_role_a_bounded_number_of_times(self) -> None:
        reads: list[None] = []

        class CountingMessage(AgentMessage):
            def __getattribute__(self, name: str) -> object:
                if name == "role":
                    reads.append(None)
                return super().__getattribute__(name)

        messages = [CountingMessage(role="system", content="s") for _ in range(500)] + [
            CountingMessage(role="user", content="u" * 10) for _ in range(50)
        ]
        knot = _make_knot()
        payload = ConversationPayload(messages)
        reads.clear()
        result = await knot.process(messages=payload, token_budget=510)
        assert len(result.data) == 501
        assert len(reads) <= len(messages)
