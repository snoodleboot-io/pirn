"""``SessionContext`` — the immutable state threaded through every knot of the session.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace

from examples.llm_agent.agent_loop.step_result import StepResult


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

    def evolve(self, **changes) -> SessionContext:
        return replace(self, **changes)
