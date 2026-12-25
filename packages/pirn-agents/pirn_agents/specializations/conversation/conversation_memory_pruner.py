"""``ConversationMemoryPruner`` — prune conversation history to fit token budget.

Algorithm:
    1. Receive the resolved ``messages`` (a ``ConversationPayload``) and ``token_budget``.
    2. Validate input types at process time.
    3. Sum character lengths of all messages as a proxy for token count.
    4. While total > token_budget: remove the oldest non-system message.
    5. If no prunable message remains, stop (system messages are preserved).
    6. Return the pruned window derived from ``messages``, so its
       ``ConversationFrame`` is carried forward, with ``truncated`` set when a
       message was removed.

Math:
    With :math:`T = \\sum_{m \\in \\text{messages}} \\text{len}(m.\\text{content})`
    (character count as the token proxy):

    $$
    \\text{prune} = T > \\text{token\\_budget}
    $$

    Each pruning step drops the oldest remaining non-system message and
    recomputes :math:`T`; the loop stops once :math:`T \\leq
    \\text{token\\_budget}` or no non-system message remains, whichever comes
    first — a history made entirely of system messages is returned unpruned
    even if it exceeds the budget.

References:
    - OpenAI documentation on managing conversation context windows.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class ConversationMemoryPruner(Knot):
    """Remove oldest non-system turns until history fits within token budget."""

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        token_budget: Knot | int = 50,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(messages=messages, token_budget=token_budget, _config=_config, **kwargs)

    async def process(
        self,
        messages: ConversationPayload,
        token_budget: int = 50,
        **_: Any,
    ) -> ConversationPayload:
        """Prune oldest non-system messages until the history fits within token_budget.

        Args:
            messages: The conversation window to prune, oldest message first.
            token_budget: Maximum total character count allowed after pruning.

        Returns:
            ``messages`` derived with the pruned AgentMessage tuple that fits within the
            token budget, always preserving system messages. The incoming
            ``ConversationFrame`` is carried forward (ADR agents-speaks-core WS6b;
            PIR-874, PIR-897); ``truncated`` becomes ``True`` when this knot removed a
            message and otherwise keeps its incoming value. ``token_count`` is carried
            forward untouched: the budget here is a character-count proxy, not a
            token count.

        Raises:
            TypeError: If messages is not a ConversationPayload or any element of it
                is not an AgentMessage instance.
            ValueError: If token_budget is not a positive int.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "ConversationMemoryPruner: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        if not isinstance(token_budget, int) or token_budget <= 0:
            raise ValueError(
                "ConversationMemoryPruner: token_budget must be a positive "
                f"int, got {token_budget!r}"
            )
        for index, msg in enumerate(messages.data):
            if not isinstance(msg, AgentMessage):
                raise TypeError(
                    f"ConversationMemoryPruner: messages[{index}] must be an "
                    f"AgentMessage, got {type(msg).__name__}"
                )
        result = list(messages.data)
        total = sum(len(msg.content) for msg in result)
        prunable_index = self._oldest_prunable(result)
        while total > token_budget and prunable_index is not None:
            total -= len(result.pop(prunable_index).content)
            prunable_index = self._oldest_prunable(result)
        removed = len(result) < len(messages.data)
        return messages.derive(result, truncated=messages.metadata.truncated or removed)

    @staticmethod
    def _oldest_prunable(messages: Sequence[AgentMessage]) -> int | None:
        """Index of the oldest non-system message, or ``None`` when only system turns remain."""
        return next((i for i, msg in enumerate(messages) if msg.role != "system"), None)
