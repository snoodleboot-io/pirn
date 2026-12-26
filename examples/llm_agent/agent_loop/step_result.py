"""``StepResult`` — the recorded outcome of one executed action.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class StepResult:
    """One action's output, tagged with where in the session it happened."""

    iteration: int
    msg_idx: int
    action_type: str  # "tool_call" | "mcp_call" | "subagent"
    name: str
    output: str
