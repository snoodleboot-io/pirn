"""``ActionPlanner`` — the heuristic that picks the next actions for a message.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

from typing import ClassVar

from examples.llm_agent.agent_loop.fake_backends import FakeBackends
from examples.llm_agent.agent_loop.planned_action import PlannedAction
from examples.llm_agent.agent_loop.session_context import SessionContext


class ActionPlanner:
    """Plans the next actions for the current message."""

    _max_iterations_per_msg: ClassVar[int] = 4

    @classmethod
    def plan_next_actions(cls, ctx: SessionContext) -> list[PlannedAction]:
        """Plan the next actions for the current message.

        Seeds the RNG from (current_message, run_seed, iteration) so the same
        message with a different seed produces a different action mix.  Later
        iterations lean toward synthesis; earlier ones gather data in parallel.
        """
        rng = FakeBackends.rng(ctx, extra="plan")
        task = ctx.current_message.lower()
        msg_steps = [s for s in ctx.scratchpad if s.msg_idx == ctx.msg_idx]

        if msg_steps and ctx.msg_iteration >= 2:
            if rng.random() < 0.6 or ctx.msg_iteration >= cls._max_iterations_per_msg - 1:
                context = " | ".join(s.output for s in msg_steps[-3:])
                return [PlannedAction("subagent", "summarise", {"context": context})]

        actions: list[PlannedAction] = []

        if "weather" in task:
            locs = ["London", "Tokyo", "New York", "Paris", "Berlin"]
            n_locs = rng.randint(1, min(3, 1 + ctx.msg_iteration))
            chosen = rng.sample(locs, n_locs)
            actions += [
                PlannedAction("tool_call", "get_weather", {"location": loc}) for loc in chosen
            ]

        if any(w in task for w in ["calculat", "percent", "interest", "cost"]):
            expr = rng.choice(["150 * 1.2", "5000 * 0.035 * 10", "280 * 0.15", "99 * 12"])
            actions.append(PlannedAction("tool_call", "calculate", {"expression": expr}))

        if any(w in task for w in ["research", "find", "look up", "search"]):
            mcp_name = rng.choice(["web_search", "kb_search"])
            actions.append(PlannedAction("mcp_call", mcp_name, {"query": task[:60]}))

        if any(w in task for w in ["policy", "refund", "cancel", "plan"]):
            actions.append(PlannedAction("mcp_call", "kb_search", {"query": task[:50]}))

        if any(w in task for w in ["write", "draft", "email", "report", "summarise", "summary"]):
            context = " | ".join(s.output for s in msg_steps) or task
            sub_name = rng.choice(["summarise", "draft_email", "analyse"])
            actions.append(PlannedAction("subagent", sub_name, {"context": context[:200]}))

        if any(w in task for w in ["url", "page", "fetch", "scrape"]):
            actions.append(PlannedAction("mcp_call", "fetch_url", {"url": "https://example.com"}))

        if not actions:
            actions.append(
                rng.choice(
                    [
                        PlannedAction("mcp_call", "web_search", {"query": task[:60]}),
                        PlannedAction("tool_call", "get_weather", {"location": "London"}),
                        PlannedAction("subagent", "analyse", {"context": task}),
                    ]
                )
            )

        msg_types = {s.action_type for s in msg_steps}
        if rng.random() < 0.35 and len(actions) < 4 and "subagent" not in msg_types:
            actions.append(
                rng.choice(
                    [
                        PlannedAction("mcp_call", "web_search", {"query": f"{task[:30]} latest"}),
                        PlannedAction("tool_call", "calculate", {"expression": "100 * 1.035 ** 5"}),
                    ]
                )
            )

        return actions
