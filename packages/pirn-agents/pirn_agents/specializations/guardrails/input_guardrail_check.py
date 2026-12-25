"""``InputGuardrailCheck`` — pre-prompt safety check.

A :class:`SubTapestry` wrapping :class:`InputMessageScrubber`. Scans
incoming :class:`AgentMessage`s for prompt-injection deny patterns
(raises :class:`ValueError` on a match) and redacts PII matches.
Returns the scrubber's :class:`ConversationPayload` of cleaned messages so downstream knots can wire
straight onto this knot's output.

Deny-pattern checking runs synchronously *before* the inner tapestry
spins up so a :class:`ValueError` propagates straight out of the
SubTapestry's ``process`` without being wrapped in
:class:`SubTapestryError` — the inner pipeline only handles the PII
redaction stage.

Algorithm:
    1. Compile each deny pattern string using
       :meth:`SafePatternCompiler.compile_safe_pattern`;
       raise :class:`ValueError` on invalid regex.
    2. Iterate over the messages of the incoming :class:`ConversationPayload` in order:
       a. Raise :class:`TypeError` if an element is not an :class:`AgentMessage`.
       b. Raise :class:`ValueError` immediately if any compiled deny pattern
          matches the message content.
    3. Run an inner :class:`Tapestry` containing a single
       :class:`InputMessageScrubber` over the same payload with
       ``deny_patterns=()`` and ``pii_patterns`` forwarded from the caller.
    4. Return the :class:`ConversationPayload` of cleaned :class:`AgentMessage`
       instances produced by the inner scrubber.


References:
    - pirn-native: :class:`pirn_agents.specializations.guardrails.input_message_scrubber.InputMessageScrubber`
    - pirn-native: :class:`pirn_agents.types.messaging.agent_message.AgentMessage`
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.security._safe_pattern_compiler import SafePatternCompiler
from pirn_agents.specializations.base.agent_pipeline import AgentPipeline
from pirn_agents.specializations.guardrails.input_message_scrubber import (
    InputMessageScrubber,
)
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class InputGuardrailCheck(AgentPipeline):
    """Pre-prompt deny + PII redaction gate over agent messages."""

    #: Stateless helper shared across instances (Knot Rule 4 — class-level constant).
    _pattern_compiler: ClassVar[SafePatternCompiler] = SafePatternCompiler()

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        deny_patterns: Knot | Sequence[str],
        pii_patterns: Knot | Sequence[str] = (),
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            messages=messages,
            deny_patterns=deny_patterns,
            pii_patterns=pii_patterns,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        messages: ConversationPayload,
        deny_patterns: Sequence[str] = (),
        pii_patterns: Sequence[str] = (),
        **_: Any,
    ) -> Knot:
        """Reject messages matching deny patterns and redact PII, returning the cleaned message tuple.

        Args:
            messages: The conversation window to validate and scrub.

        Returns:
            A ConversationPayload of cleaned AgentMessage instances with PII redacted
            (the scrubber's output, which carries ``messages``' ``ConversationFrame``
            forward; ADR agents-speaks-core WS6b; PIR-874, PIR-897).

        Raises:
            TypeError: If messages is not a ConversationPayload or any element of it is
                not an AgentMessage.
            ValueError: If any message content matches a deny pattern.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "InputGuardrailCheck: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        deny_compiled = [
            self._pattern_compiler.compile_safe_pattern(
                raw, index=i, owner="InputGuardrailCheck", field="deny_patterns"
            )
            for i, raw in enumerate(deny_patterns)
        ]
        for index, message in enumerate(messages.data):
            if not isinstance(message, AgentMessage):
                raise TypeError(
                    f"InputGuardrailCheck: messages[{index}] must be an "
                    f"AgentMessage, got {type(message).__name__}"
                )
            for pattern in deny_compiled:
                if pattern.search(message.content):
                    raise ValueError(
                        f"InputGuardrailCheck: messages[{index}] matched deny "
                        f"pattern {pattern.pattern!r}"
                    )
        return InputMessageScrubber(
            messages=messages,
            deny_patterns=(),
            pii_patterns=tuple(pii_patterns),
            _config=KnotConfig(id="scrub"),
        )
