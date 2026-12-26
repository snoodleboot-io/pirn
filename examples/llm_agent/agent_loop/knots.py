"""Action knot factories for the ``examples.llm_agent.agent_loop`` example."""

from __future__ import annotations

import asyncio

from pirn.core.knot_factory import KnotFactory

from examples.llm_agent.agent_loop.fake_backends import FakeBackends
from examples.llm_agent.agent_loop.planned_action import PlannedAction
from examples.llm_agent.agent_loop.session_context import SessionContext
from examples.llm_agent.agent_loop.step_result import StepResult


@KnotFactory.knot
async def run_tool_call(action: PlannedAction, ctx: SessionContext, **_) -> StepResult:
    """Execute a local tool function."""
    rng = FakeBackends.rng(ctx, extra=action.name)
    output = FakeBackends.tool(action.name, action.args, rng)
    return StepResult(
        iteration=ctx.iteration,
        msg_idx=ctx.msg_idx,
        action_type="tool_call",
        name=action.name,
        output=output,
    )


@KnotFactory.knot
async def run_mcp_call(action: PlannedAction, ctx: SessionContext, **_) -> StepResult:
    """Execute a remote MCP service call (simulated)."""
    await asyncio.sleep(0)
    rng = FakeBackends.rng(ctx, extra=action.name)
    output = FakeBackends.mcp(action.name, action.args, rng)
    return StepResult(
        iteration=ctx.iteration,
        msg_idx=ctx.msg_idx,
        action_type="mcp_call",
        name=action.name,
        output=output,
    )


@KnotFactory.knot
async def prepare_context(raw: str, **__) -> str:
    """Trim the subagent's input context."""
    return raw[:300].strip()
