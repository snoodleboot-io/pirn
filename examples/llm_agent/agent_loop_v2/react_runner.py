"""``ReActRunner`` — ReActLoop inner pipeline, reason + act with stub tools.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.nodes.sub_tapestry import SubTapestry
from pirn_agents.specializations.react.react_loop import ReActLoop
from pirn_agents.types.messaging.conversation_payload import ConversationPayload

from examples.llm_agent.agent_loop_v2.agent_toolkit import AgentToolkit
from examples.llm_agent.agent_loop_v2.planned_action import PlannedAction
from examples.llm_agent.agent_loop_v2.session_context import SessionContext


class ReActRunner(SubTapestry):
    """ReActLoop inner pipeline — reason + act with stub tools."""

    async def process(self, ctx: SessionContext, action: PlannedAction, **_: Any) -> Knot:
        msgs = ctx.seed_messages(
            system=(
                "You are a research assistant. Use the search, calculate, or lookup tools "
                "as needed. When you have enough information emit: Final Answer: <text>"
            ),
        )
        return ReActLoop(
            messages=ConversationPayload(msgs),
            llm=AgentToolkit.llm(),
            tools=list(AgentToolkit.all_tools()),
            max_iterations=3,
            _config=KnotConfig(id="react_loop"),
        )
