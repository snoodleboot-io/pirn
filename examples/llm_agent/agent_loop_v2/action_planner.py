"""``ActionPlanner`` — the heuristic that picks the next action types for a message.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

import hashlib
import random
from typing import ClassVar

from examples.llm_agent.agent_loop_v2.planned_action import PlannedAction
from examples.llm_agent.agent_loop_v2.session_context import SessionContext


class ActionPlanner:
    """Plans the next actions for the current message."""

    _max_iterations_per_msg: ClassVar[int] = 4

    @staticmethod
    def rng(ctx: SessionContext, extra: str = "") -> random.Random:
        """Deterministic RNG seeded from current message + run_seed + iteration."""
        key = f"{ctx.current_message}|{ctx.run_seed}|{ctx.iteration}|{extra}"
        seed = int(hashlib.md5(key.encode()).hexdigest(), 16) % (2**32)
        return random.Random(seed)

    @classmethod
    def plan_next_actions(cls, ctx: SessionContext) -> list[PlannedAction]:
        """Pick action types for this iteration.

        Later iterations lean toward synthesis (llm_task); early iterations
        prefer data-gathering (react/planner).
        """
        rng = cls.rng(ctx, extra="plan")
        task = ctx.current_message.lower()
        msg_steps = [s for s in ctx.scratchpad if s.msg_idx == ctx.msg_idx]

        if msg_steps and ctx.msg_iteration >= 2:
            if rng.random() < 0.6 or ctx.msg_iteration >= cls._max_iterations_per_msg - 1:
                return [PlannedAction("llm_task", "synthesise")]

        actions: list[PlannedAction] = []

        if any(w in task for w in ["research", "find", "search", "explain", "quantum"]):
            actions.append(PlannedAction("react", "research"))

        if any(w in task for w in ["calculat", "percent", "interest", "cost", "plan"]):
            actions.append(PlannedAction("planner", "compute"))

        if any(w in task for w in ["write", "draft", "email", "report", "summarise", "summary"]):
            actions.append(PlannedAction("llm_task", "draft"))

        if any(w in task for w in ["weather", "forecast", "advisory"]):
            actions.append(PlannedAction("react", "weather_lookup"))

        if any(w in task for w in ["policy", "refund", "cancel", "lookup"]):
            actions.append(PlannedAction("planner", "policy_lookup"))

        if not actions:
            actions.append(
                rng.choice(
                    [
                        PlannedAction("react", "explore"),
                        PlannedAction("llm_task", "analyse"),
                        PlannedAction("planner", "investigate"),
                    ]
                )
            )

        if rng.random() < 0.25 and len(actions) < 3:
            actions.append(PlannedAction("llm_task", "context_build"))

        return actions
