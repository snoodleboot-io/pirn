"""``AgentDecider`` — integrates action results and spawns the next planner or terminal.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from examples.llm_agent.agent_loop.agent_planner import AgentPlanner
from examples.llm_agent.agent_loop.fake_backends import FakeBackends
from examples.llm_agent.agent_loop.session_context import SessionContext
from examples.llm_agent.agent_loop.session_finalizer import SessionFinalizer
from examples.llm_agent.agent_loop.step_result import StepResult


class AgentDecider(Knot):
    """Integrates action results, updates context, and spawns the next planner or terminal.

    ``results`` arrives from the aggregator (a real data edge).
    ``ctx`` arrives from the planner that spawned this decider (a real data edge).
    """

    _max_total_iterations: ClassVar[int] = 20

    async def process(
        self, results: list[StepResult], ctx: SessionContext, **_: Any
    ) -> SessionContext:
        new_scratchpad = ctx.scratchpad + tuple(results)
        new_ctx = ctx.evolve(scratchpad=new_scratchpad)

        # Resolved when a synthesis subagent ran.
        if results and results[-1].action_type == "subagent":
            new_ctx = new_ctx.evolve(
                responses=(*new_ctx.responses, results[-1].output),
                msg_idx=new_ctx.msg_idx + 1,
                msg_iteration=0,
            )
        else:
            rng = FakeBackends.rng(new_ctx, extra="termination")
            msg_steps = [s for s in new_scratchpad if s.msg_idx == new_ctx.msg_idx]
            if len(msg_steps) >= 2 and rng.random() < 0.5:
                ctx_str = " | ".join(s.output for s in msg_steps[-3:])
                new_ctx = new_ctx.evolve(
                    responses=(
                        *new_ctx.responses,
                        f"Resolved after {new_ctx.msg_iteration} iterations: {ctx_str[:120]}",
                    ),
                    msg_idx=new_ctx.msg_idx + 1,
                    msg_iteration=0,
                )

        store = Tapestry.current_store()
        if store is None:
            return new_ctx

        if not new_ctx.done and new_ctx.iteration < self._max_total_iterations:
            store.register(
                AgentPlanner(ctx=self, _config=KnotConfig(id=new_ctx.planner_id, validate_io=False))
            )
        else:
            store.register(
                SessionFinalizer(
                    state=self,
                    _config=KnotConfig(id=SessionFinalizer.node_id(), validate_io=False),
                )
            )

        return new_ctx
