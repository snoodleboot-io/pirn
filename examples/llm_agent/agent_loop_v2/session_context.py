"""``SessionContext`` — the immutable state threaded through every knot of the session.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Any

from pirn_agents.types.messaging.agent_message import AgentMessage

from examples.llm_agent.agent_loop_v2.step_result import StepResult


@dataclass(frozen=True)
class SessionContext:
    """Messages, progress counters, scratchpad and responses of one agent session."""

    messages: tuple[str, ...]
    run_seed: int
    msg_idx: int = 0
    msg_iteration: int = 0
    iteration: int = 0
    scratchpad: tuple[StepResult, ...] = ()
    responses: tuple[str, ...] = ()

    @property
    def current_message(self) -> str:
        return self.messages[self.msg_idx]

    @property
    def done(self) -> bool:
        return self.msg_idx >= len(self.messages)

    @property
    def planner_id(self) -> str:
        """Short human-readable ID for an ``AgentPlanner`` from message content + position."""
        words = re.sub(r"[^a-z0-9\s]", "", self.current_message.lower()).split()[:3]
        slug = "_".join(words)
        return f"{slug}__m{self.msg_idx + 1}i{self.msg_iteration + 1}"

    def evolve(self, **changes: Any) -> SessionContext:
        return replace(self, **changes)

    def seed_messages(self, system: str) -> tuple[AgentMessage, ...]:
        """System prompt plus the current message, annotated with recent findings."""
        prior = " | ".join(s.response.data[:60] for s in self.scratchpad[-3:])
        user_content = self.current_message
        if prior:
            user_content = f"{user_content}\n\nPrior findings: {prior}"
        return (
            AgentMessage(role="system", content=system),
            AgentMessage(role="user", content=user_content),
        )
