"""Unit tests for :class:`ContextBuilder`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.tapestry import Tapestry

from pirn_agents.input.context_builder import ContextBuilder
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


def _make_knot() -> ContextBuilder:
    @KnotFactory.knot
    async def _m() -> tuple:
        return ()

    with Tapestry():
        upstream = _m(_config=KnotConfig(id="m"))
        return ContextBuilder(messages=upstream, _config=KnotConfig(id="ctx"))


_MESSAGES = (
    AgentMessage(role="user", content="hi"),
    AgentMessage(role="assistant", content="ok"),
)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_builds_context_without_system_prompt(self) -> None:
        k = _make_knot()
        ctx: ConversationPayload = await k.process(
            messages=ConversationPayload(_MESSAGES), system_prompt=None
        )
        assert isinstance(ctx, ConversationPayload)
        assert len(ctx.data) == 2

    async def test_prepends_system_prompt(self) -> None:
        k = _make_knot()
        ctx: ConversationPayload = await k.process(
            messages=ConversationPayload(_MESSAGES), system_prompt="Be helpful."
        )
        assert ctx.data[0].role == "system"
        assert ctx.data[0].content == "Be helpful."
        assert len(ctx.data) == 3

    async def test_rejects_non_string_system_prompt(self) -> None:
        k = _make_knot()
        with self.assertRaisesRegex(TypeError, "system_prompt"):
            await k.process(
                messages=ConversationPayload(),
                system_prompt=42,  # pyright: ignore[reportArgumentType]  # int instead of string prompt: exercises the type check
            )

    async def test_rejects_empty_system_prompt(self) -> None:
        k = _make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await k.process(messages=ConversationPayload(), system_prompt="")

    async def test_rejects_non_sequence_messages(self) -> None:
        k = _make_knot()
        with self.assertRaises(TypeError):
            await k.process(
                messages="not a sequence",  # pyright: ignore[reportArgumentType]  # string instead of message sequence: exercises the type check
                system_prompt=None,
            )
