"""``PlannedAction`` — one action the planner has decided to run.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PlannedAction:
    """An action type, the name of the tool/service/subagent, and its arguments."""

    action_type: str  # "tool_call" | "mcp_call" | "subagent"
    name: str
    args: dict
