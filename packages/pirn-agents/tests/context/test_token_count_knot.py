"""Unit tests for :class:`TokenCountKnot`."""

from __future__ import annotations

import unittest

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.tapestry import Tapestry

from pirn_agents.context.token_count_knot import TokenCountKnot
from pirn_agents.context.token_counter import TokenCounter
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.context._stubs import StubWordTokenEstimator


def _make_knot() -> TokenCountKnot:
    @KnotFactory.knot
    async def _c() -> TokenCounter:
        return TokenCounter(estimator=StubWordTokenEstimator())

    @KnotFactory.knot
    async def _m() -> ConversationPayload:
        return ConversationPayload()

    with Tapestry():
        counter = _c(_config=KnotConfig(id="c"))
        messages = _m(_config=KnotConfig(id="m"))
        return TokenCountKnot(counter=counter, messages=messages, _config=KnotConfig(id="count"))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_counts_messages(self) -> None:
        k = _make_knot()
        counter = TokenCounter(estimator=StubWordTokenEstimator(), per_message_overhead=0)
        messages = (
            AgentMessage(role="user", content="one two"),
            AgentMessage(role="assistant", content="three"),
        )
        assert await k.process(counter=counter, messages=ConversationPayload(messages)) == 3

    async def test_rejects_non_counter(self) -> None:
        k = _make_knot()
        result = await k({"counter": "nope", "messages": ConversationPayload()})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"


if __name__ == "__main__":
    unittest.main()
