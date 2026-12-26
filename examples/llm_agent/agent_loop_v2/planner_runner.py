"""``PlannerRunner`` — ContextBuilder → Planner → PlanFirstStep → ToolRouter → ToolExecutor.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry
from pirn_agents.input.context_builder import ContextBuilder
from pirn_agents.planning.planner import Planner
from pirn_agents.planning.tool_executor import ToolExecutor
from pirn_agents.planning.tool_router import ToolRouter
from pirn_agents.types.messaging.conversation_payload import ConversationPayload

from examples.llm_agent.agent_loop_v2.agent_toolkit import AgentToolkit
from examples.llm_agent.agent_loop_v2.plan_first_step import PlanFirstStep
from examples.llm_agent.agent_loop_v2.planned_action import PlannedAction
from examples.llm_agent.agent_loop_v2.session_context import SessionContext
from examples.llm_agent.agent_loop_v2.tool_result_wrapper import ToolResultWrapper


class PlannerRunner(SubTapestry):
    """ContextBuilder → Planner → PlanFirstStep → ToolRouter → ToolExecutor.

    The planner LLM is scripted to emit steps containing tool names so
    ``ToolRouter`` can match them.  ``PlanFirstStep`` extracts the first
    step string from the ``Plan`` before passing it to ``ToolRouter``.
    """

    async def process(self, ctx: SessionContext, action: PlannedAction, **_: Any) -> Knot:
        msgs = ctx.seed_messages(
            system=(
                "You are a planning assistant. Produce a numbered list of steps. "
                "Each step must start with a tool name (search, calculate, or lookup) "
                "followed by a colon and a description. One step per line."
            ),
        )
        msgs_param = Parameter(
            "messages",
            ConversationPayload,
            default=ConversationPayload(msgs),
            _config=KnotConfig(id="msgs"),
        )
        context_k = ContextBuilder(messages=msgs_param, _config=KnotConfig(id="ctx"))
        plan_k = Planner(
            context=context_k, llm=AgentToolkit.planner_llm(), _config=KnotConfig(id="plan")
        )
        step_k = PlanFirstStep(plan=plan_k, _config=KnotConfig(id="step"))
        router_k = ToolRouter(
            step=step_k,
            tools=list(AgentToolkit.all_tools()),
            _config=KnotConfig(id="route"),
        )
        exec_k = ToolExecutor(
            call=router_k,
            tools=list(AgentToolkit.all_tools()),
            _config=KnotConfig(id="exec"),
        )
        return ToolResultWrapper(exec_out=exec_k, _config=KnotConfig(id="out"))
