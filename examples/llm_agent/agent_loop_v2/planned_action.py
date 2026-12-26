"""``PlannedAction`` — one action the planner has decided to run.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class PlannedAction:
    """An action type and a name for it."""

    action_type: str  # "llm_task" | "react" | "planner"
    name: str
