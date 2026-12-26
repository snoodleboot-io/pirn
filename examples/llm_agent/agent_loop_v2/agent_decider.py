"""``AgentDecider`` — integrates results and spawns the next planner or finaliser.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry
from pirn_agents.types.messaging.agent_response import AgentResponse

from examples.llm_agent.agent_loop_v2.action_planner import ActionPlanner
from examples.llm_agent.agent_loop_v2.agent_planner import AgentPlanner
from examples.llm_agent.agent_loop_v2.session_context import SessionContext
from examples.llm_agent.agent_loop_v2.session_finalizer import SessionFinalizer
from examples.llm_agent.agent_loop_v2.step_result import StepResult


class AgentDecider(Knot):
    """Integrates AgentResponse results and spawns the next planner or finaliser."""

    _max_iterations_per_msg: ClassVar[int] = 4
    _max_total_iterations: ClassVar[int] = 20

    async def process(
        self,
        results: list[AgentResponse],
        ctx: SessionContext,
        **_: Any,
    ) -> SessionContext:
        step_results = tuple(
            StepResult(
                iteration=ctx.iteration,
                msg_idx=ctx.msg_idx,
                action_type="agent",
                name=f"step_{j}",
                response=r,
            )
            for j, r in enumerate(results)
            if isinstance(r, AgentResponse)
        )
        new_ctx = ctx.evolve(scratchpad=ctx.scratchpad + step_results)

        rng = ActionPlanner.rng(new_ctx, extra="termination")
        msg_steps = [s for s in new_ctx.scratchpad if s.msg_idx == new_ctx.msg_idx]

        synthesised = any(
            "Final Answer" in s.response.data or "synthesise" in s.response.data
            for s in step_results
        )
        enough = len(msg_steps) >= 2 and rng.random() < 0.55

        if synthesised or enough or new_ctx.msg_iteration >= self._max_iterations_per_msg:
            best = max(step_results, key=lambda s: len(s.response.data), default=None)
            summary = best.response.data[:120] if best else "Completed."
            new_ctx = new_ctx.evolve(
                responses=(*new_ctx.responses, summary),
                msg_idx=new_ctx.msg_idx + 1,
                msg_iteration=0,
            )

        store = Tapestry.current_store()
        if store is None:
            return new_ctx

        if not new_ctx.done and new_ctx.iteration < self._max_total_iterations:
            store.register(
                AgentPlanner(
                    ctx=self,
                    _config=KnotConfig(id=new_ctx.planner_id, validate_io=False),
                )
            )
        else:
            store.register(
                SessionFinalizer(
                    state=self,
                    _config=KnotConfig(id=SessionFinalizer.node_id(), validate_io=False),
                )
            )

        return new_ctx
