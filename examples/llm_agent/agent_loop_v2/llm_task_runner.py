"""``LLMTaskRunner`` — ContextBuilder → LLMCall → OutputParser inner pipeline.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry
from pirn_agents.generation.llm_call import LLMCall
from pirn_agents.generation.output_parser import OutputParser
from pirn_agents.input.context_builder import ContextBuilder
from pirn_agents.types.messaging.conversation_payload import ConversationPayload

from examples.llm_agent.agent_loop_v2.agent_toolkit import AgentToolkit
from examples.llm_agent.agent_loop_v2.planned_action import PlannedAction
from examples.llm_agent.agent_loop_v2.session_context import SessionContext


class LLMTaskRunner(SubTapestry):
    """ContextBuilder → LLMCall → OutputParser inner pipeline."""

    async def process(self, ctx: SessionContext, action: PlannedAction, **_: Any) -> Knot:
        msgs = ctx.seed_messages(
            system="You are a helpful assistant. Answer the user's question clearly and concisely.",
        )
        msgs_param = Parameter(
            "messages",
            ConversationPayload,
            default=ConversationPayload(msgs),
            _config=KnotConfig(id="msgs"),
        )
        context_k = ContextBuilder(messages=msgs_param, _config=KnotConfig(id="ctx"))
        llm_k = LLMCall(context=context_k, llm=AgentToolkit.llm(), _config=KnotConfig(id="call"))
        return OutputParser(response=llm_k, _config=KnotConfig(id="out"))
