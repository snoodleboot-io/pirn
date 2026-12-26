"""``AgentPlanner`` — plans actions and registers them into the running tapestry.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.nodes.aggregator import Aggregator
from pirn.tapestry import Tapestry

from examples.llm_agent.agent_loop.action_planner import ActionPlanner
from examples.llm_agent.agent_loop.knots import run_mcp_call, run_tool_call
from examples.llm_agent.agent_loop.session_context import SessionContext
from examples.llm_agent.agent_loop.sub_agent_runner import SubAgentRunner


class AgentPlanner(Knot):
    """Plans the next set of actions and registers them directly into the running tapestry.

    Outputs the updated context (with bumped iteration counters) so that action
    knots wired to ``ctx=self`` receive it as a data input.
    """

    async def process(self, ctx: SessionContext, **_: Any) -> SessionContext:
        # AgentPlanner and AgentDecider register each other at run time, so the
        # decider is imported here to avoid an import cycle between the two modules.
        from examples.llm_agent.agent_loop.agent_decider import AgentDecider

        new_ctx = ctx.evolve(iteration=ctx.iteration + 1, msg_iteration=ctx.msg_iteration + 1)
        actions = ActionPlanner.plan_next_actions(new_ctx)

        store = Tapestry.current_store()
        if store is None:
            return new_ctx

        prefix = self.knot_id
        action_knots: dict[str, Knot] = {}

        for i, action in enumerate(actions):
            node_id = f"{prefix}__act_{i}"
            if action.action_type == "tool_call":
                ak: Knot = run_tool_call(
                    action=action, ctx=self, _config=KnotConfig(id=node_id, validate_io=False)
                )
            elif action.action_type == "mcp_call":
                ak = run_mcp_call(
                    action=action, ctx=self, _config=KnotConfig(id=node_id, validate_io=False)
                )
            else:
                ak = SubAgentRunner(
                    action=action, ctx=self, _config=KnotConfig(id=node_id, validate_io=False)
                )
            store.register(ak)
            action_knots[f"r{i}"] = ak

        agg = Aggregator(
            combine=lambda **kw: list(kw.values()),
            _config=KnotConfig(id=f"{prefix}__agg", validate_io=False),
            **action_knots,
        )
        store.register(agg)

        decider = AgentDecider(
            results=agg,
            ctx=self,
            _config=KnotConfig(id=f"{prefix}__decide", validate_io=False),
        )
        store.register(decider)

        return new_ctx
