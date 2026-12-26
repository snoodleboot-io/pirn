"""``SubAgentRunner`` — runs a sub-agent as its own inner tapestry.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry

from examples.llm_agent.agent_loop.fake_backends import FakeBackends
from examples.llm_agent.agent_loop.knots import prepare_context
from examples.llm_agent.agent_loop.planned_action import PlannedAction
from examples.llm_agent.agent_loop.session_context import SessionContext
from examples.llm_agent.agent_loop.step_result import StepResult


class SubAgentRunner(SubTapestry):
    """Run a sub-agent as its own inner tapestry (prepare_context → execute_subagent)."""

    async def process(self, action: PlannedAction, ctx: SessionContext, **_: Any) -> Knot:
        rng = FakeBackends.rng(ctx, extra=action.name)
        context = action.args.get("context", ctx.current_message)

        # design-decision-override: the knot must close over this call's action, ctx and rng;
        # they are per-invocation state, not graph inputs, so it cannot be a module-level knot.
        @KnotFactory.knot
        async def execute_subagent(prepared: str, **__: Any) -> StepResult:
            raw_output = FakeBackends.subagent(action.name, action.args, prepared, rng)
            return StepResult(
                iteration=ctx.iteration,
                msg_idx=ctx.msg_idx,
                action_type="subagent",
                name=action.name,
                output=raw_output,
            )

        raw_p = Parameter("raw", str, default=context, _config=KnotConfig(id="context_input"))
        ctx_knot = prepare_context(raw=raw_p, _config=KnotConfig(id="prepare"))
        sink = execute_subagent(prepared=ctx_knot, _config=KnotConfig(id="subagent_output"))

        return sink
