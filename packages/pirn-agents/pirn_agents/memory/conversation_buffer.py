"""``ConversationBuffer`` — append a message to a rolling conversation window.

Algorithm:
    1. Receive the resolved ``new_message``, ``history`` (a ``ConversationPayload``,
       or ``None`` for a conversation with no prior window), and ``max_size``.
    2. Validate input types at process time.
    3. Append ``new_message`` to history.
    4. If the combined length exceeds ``max_size``, trim the oldest entries.
    5. Return the window derived from ``history``, so its ``ConversationFrame``
       is carried forward, with ``truncated`` set when an entry rolled off.


References:
    - :class:`pirn_agents.types.messaging.agent_message.AgentMessage`
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class ConversationBuffer(Knot):
    """Appends ``new_message`` to the conversation, trimming to ``max_size``.

    Acts as the agent's short-term memory window: the most recent
    ``max_size`` messages are kept; older entries roll off.
    """

    def __init__(
        self,
        *,
        new_message: Knot,
        _config: KnotConfig,
        history: Knot | ConversationPayload | None = None,
        max_size: Knot | int = 50,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            new_message=new_message,
            history=history,
            max_size=max_size,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        new_message: AgentMessage,
        history: ConversationPayload | None = None,
        max_size: int = 50,
        **_: Any,
    ) -> ConversationPayload:
        """Append new_message to the history and return the trimmed conversation window.

        Args:
            new_message: The new message to append to the conversation history.
            history: The existing conversation window, or ``None`` when there is none yet
                (the result then starts from an empty window with a default frame).
            max_size: Maximum number of messages to keep; older entries are dropped.

        Returns:
            ``history`` derived with the tuple of the most recent messages up to max_size.
            The incoming ``ConversationFrame`` is carried forward (ADR agents-speaks-core
            WS6b; PIR-874, PIR-897); ``truncated`` becomes ``True`` when this knot rolled a
            message off and otherwise keeps its incoming value.

        Raises:
            TypeError: If history is neither a ConversationPayload nor ``None``, or any of
                its elements is not an AgentMessage instance.
            ValueError: If max_size is not a positive int.
        """
        if history is None:
            history = ConversationPayload()
        if not isinstance(history, ConversationPayload):
            raise TypeError(
                "ConversationBuffer: history must be a ConversationPayload or None, "
                f"got {type(history).__name__}"
            )
        for index, message in enumerate(history.data):
            if not isinstance(message, AgentMessage):
                raise TypeError(
                    f"ConversationBuffer: history[{index}] must be an "
                    f"AgentMessage, got {type(message).__name__}"
                )
        if not isinstance(max_size, int) or max_size <= 0:
            raise ValueError(
                f"ConversationBuffer: max_size must be a positive int, got {max_size!r}"
            )
        ordered = (*history.data, new_message)
        if len(ordered) <= max_size:
            return history.derive(ordered)
        return history.derive(ordered[-max_size:], truncated=True)
