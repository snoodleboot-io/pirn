"""``TokenCountKnot`` — count the tokens of a conversation window in the graph.

Algorithm:
    1. Receive the resolved ``counter`` and ``messages`` (a ``ConversationPayload``).
    2. Validate input types at process time.
    3. Delegate the window's messages to :meth:`TokenCounter.count_messages`.
    4. Return the total token count.


References:
    - :class:`pirn_agents.context.token_counter.TokenCounter`
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.context.token_counter import TokenCounter
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class TokenCountKnot(Knot):
    """Counts the tokens of a conversation window via an injected counter."""

    def __init__(
        self,
        *,
        counter: Knot | TokenCounter,
        messages: Knot | ConversationPayload,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            counter=counter,
            messages=messages,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        counter: TokenCounter,
        messages: ConversationPayload,
        **_: Any,
    ) -> int:
        """Return the total token count of ``messages`` using ``counter``.

        Args:
            counter: The token counter to delegate to.
            messages: The conversation window whose messages are counted.

        Returns:
            The total token count including per-message overhead.

        Raises:
            TypeError: If messages is not a ConversationPayload.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "TokenCountKnot: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        return counter.count_messages(messages.data)
