"""``AgentPlanner`` — plans actions and registers the appropriate agent knots.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.nodes.aggregator import Aggregator
from pirn.tapestry import Tapestry

from examples.llm_agent.agent_loop_v2.action_planner import ActionPlanner
from examples.llm_agent.agent_loop_v2.llm_task_runner import LLMTaskRunner
from examples.llm_agent.agent_loop_v2.planner_runner import PlannerRunner
from examples.llm_agent.agent_loop_v2.react_runner import ReActRunner
from examples.llm_agent.agent_loop_v2.session_context import SessionContext


class AgentPlanner(Knot):
    """Plans next actions and registers the appropriate agent knots.

    Each action becomes a real ``pirn_agents`` SubTapestry:
    ``LLMTaskRunner``, ``ReActRunner``, or ``PlannerRunner``.
    """

    async def process(self, ctx: SessionContext, **_: Any) -> SessionContext:
        # AgentPlanner and AgentDecider register each other at run time, so the
        # decider is imported here to avoid an import cycle between the two modules.
        from examples.llm_agent.agent_loop_v2.agent_decider import AgentDecider

        new_ctx = ctx.evolve(iteration=ctx.iteration + 1, msg_iteration=ctx.msg_iteration + 1)
        actions = ActionPlanner.plan_next_actions(new_ctx)

        store = Tapestry.current_store()
        if store is None:
            return new_ctx

        prefix = self.knot_id
        action_knots: dict[str, Knot] = {}

        for i, action in enumerate(actions):
            node_id = f"{prefix}__act_{i}"
            if action.action_type == "react":
                ak: Knot = ReActRunner(
                    ctx=self,
                    action=action,
                    _config=KnotConfig(id=node_id, validate_io=False),
                )
            elif action.action_type == "planner":
                ak = PlannerRunner(
                    ctx=self,
                    action=action,
                    _config=KnotConfig(id=node_id, validate_io=False),
                )
            else:
                ak = LLMTaskRunner(
                    ctx=self,
                    action=action,
                    _config=KnotConfig(id=node_id, validate_io=False),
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
