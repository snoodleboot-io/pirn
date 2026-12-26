"""``SessionFinalizer`` — the terminal knot that surfaces the final session context.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot

from examples.llm_agent.agent_loop_v2.session_context import SessionContext


class SessionFinalizer(Knot):
    """Terminal knot — surfaces the final SessionContext as the run output."""

    _node_id: ClassVar[str] = "session_complete"

    @classmethod
    def node_id(cls) -> str:
        """The knot id the finaliser is registered under (the run output key)."""
        return cls._node_id

    async def process(self, state: SessionContext, **_: Any) -> SessionContext:
        return state
