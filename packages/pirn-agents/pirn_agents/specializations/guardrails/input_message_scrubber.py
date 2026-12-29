"""``InputMessageScrubber`` — regex-based pre-prompt safety filter.

Inner stage knot used by :class:`InputGuardrailCheck`. Walks each
incoming :class:`AgentMessage`, rejects any whose ``content`` matches
one of the deny patterns (raising :class:`ValueError`), and replaces
PII matches with ``"<redacted>"`` literal substitutes. Returns the
cleaned messages as a :class:`ConversationPayload`.

Algorithm:
    1. Compile all ``deny_patterns`` and ``pii_patterns`` strings via
       :meth:`SafePatternCompiler.compile_safe_pattern`.
    2. Iterate over the messages of the incoming :class:`ConversationPayload` in order:
       a. Raise :class:`TypeError` if an element is not an :class:`AgentMessage`.
       b. Run deny-pattern matching and raise :class:`ValueError` if any pattern
          matches the message content or any text a content block carries.
       c. Apply PII substitution, replacing each match with the literal string
          ``"<redacted>"`` -- in ``content`` and in every text-bearing block of a
          multimodal message (text, image alt text, audio transcript, file name,
          tool-result bodies). Media sources are untouched.
       The whole window is scrubbed in one worker-thread hop
       (``asyncio.to_thread``), or inline when it is short.
    3. Construct a new :class:`AgentMessage` for each input whose text changed,
       with the redacted content, the redacted ``blocks`` and all other fields
       (``role``, ``name``, ``tool_call_id``, ``created_at``) preserved; a
       message nothing matched is passed through as the same object.
    4. Return the collected messages derived from the incoming payload, so its
       ``ConversationFrame`` (session, turn, ``extra``) is carried forward.


References:
    - pirn-native: :class:`pirn_agents.types.messaging.agent_message.AgentMessage`
    - Python stdlib: :mod:`asyncio` (``to_thread``)
    - Python stdlib: :mod:`re`
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.security._safe_pattern_compiler import SafePatternCompiler
from pirn_agents.types.content.audio_block import AudioBlock
from pirn_agents.types.content.content_block import ContentBlock
from pirn_agents.types.content.file_block import FileBlock
from pirn_agents.types.content.image_block import ImageBlock
from pirn_agents.types.content.text_block import TextBlock
from pirn_agents.types.content.tool_result_block import ToolResultBlock
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class InputMessageScrubber(Knot):
    """Validates and PII-scrubs a tuple of :class:`AgentMessage`."""

    #: Stateless helper shared across instances (Knot Rule 4 — class-level constant).
    _pattern_compiler: ClassVar[SafePatternCompiler] = SafePatternCompiler()

    #: Windows with at most this many characters of message content are scrubbed
    #: inline; larger ones go to one worker thread for the whole window.
    _inline_char_limit: ClassVar[int] = 4096

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        deny_patterns: Knot | Sequence[str],
        pii_patterns: Knot | Sequence[str],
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
    ) -> ConversationPayload:
        """Validate each message against deny patterns and redact PII matches, returning cleaned messages.

        Args:
            messages: The conversation window to validate and redact.

        Returns:
            ``messages`` derived with the tuple of AgentMessage instances with PII redacted
            and deny patterns checked — the incoming ``ConversationFrame`` carried forward
            unchanged (ADR agents-speaks-core WS6b; PIR-874, PIR-897).

        Raises:
            TypeError: If messages is not a ConversationPayload or any element of it is
                not an AgentMessage.
            ValueError: If any message content matches a deny pattern.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "InputMessageScrubber: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        deny_compiled = tuple(
            self._pattern_compiler.compile_safe_pattern(
                raw, index=i, owner="InputMessageScrubber", field="deny_patterns"
            )
            for i, raw in enumerate(deny_patterns)
        )
        pii_compiled = tuple(
            self._pattern_compiler.compile_safe_pattern(
                raw, index=i, owner="InputMessageScrubber", field="pii_patterns"
            )
            for i, raw in enumerate(pii_patterns)
        )
        window = tuple(messages.data)
        # One hop for the whole window, and none at all for a short one: a regex
        # over a few hundred characters costs less than a thread round trip.
        if sum(len(getattr(m, "content", "")) for m in window) <= self._inline_char_limit:
            cleaned = self._scrub_window(window, deny_compiled, pii_compiled)
        else:
            cleaned = await asyncio.to_thread(
                self._scrub_window, window, deny_compiled, pii_compiled
            )
        return messages.derive(cleaned)

    @staticmethod
    def _scrub_window(
        window: Sequence[object],
        deny: Sequence[re.Pattern[str]],
        pii: Sequence[re.Pattern[str]],
    ) -> tuple[AgentMessage, ...]:
        """Validate, deny-check and redact ``window`` in order (blocking; run off-loop if large).

        A message the scrubber leaves unchanged is returned as the very same
        object rather than rebuilt.
        """
        cleaned: list[AgentMessage] = []
        for index, message in enumerate(window):
            if not isinstance(message, AgentMessage):
                raise TypeError(
                    f"InputMessageScrubber: messages[{index}] must be an "
                    f"AgentMessage, got {type(message).__name__}"
                )
            denied = InputMessageScrubber._first_deny_match(deny, message.content)
            if denied is None and message.blocks is not None:
                for block in message.blocks:
                    denied = InputMessageScrubber._first_block_deny_match(deny, block)
                    if denied is not None:
                        break
            if denied is not None:
                raise ValueError(
                    f"InputMessageScrubber: messages[{index}] matched "
                    f"deny pattern {denied.pattern!r}"
                )
            redacted_content = InputMessageScrubber._redact_pii(pii, message.content)
            blocks = message.blocks
            redacted_blocks = (
                None
                if blocks is None
                else tuple(InputMessageScrubber._redact_block(pii, block) for block in blocks)
            )
            if redacted_content == message.content and redacted_blocks == blocks:
                cleaned.append(message)
                continue
            cleaned.append(
                AgentMessage(
                    role=message.role,
                    content=redacted_content,
                    name=message.name,
                    tool_call_id=message.tool_call_id,
                    created_at=message.created_at,
                    blocks=redacted_blocks,
                )
            )
        return tuple(cleaned)

    @staticmethod
    def _text_fields(block: ContentBlock) -> dict[str, str]:
        """Return the block's own free-text fields (``field name -> text``), if any."""
        if isinstance(block, TextBlock):
            return {"text": block.text}
        if isinstance(block, ImageBlock):
            return {"alt_text": block.alt_text} if block.alt_text else {}
        if isinstance(block, AudioBlock):
            return {"transcript": block.transcript} if block.transcript else {}
        if isinstance(block, FileBlock):
            return {"filename": block.filename} if block.filename else {}
        return {}

    @staticmethod
    def _first_block_deny_match(
        patterns: Sequence[re.Pattern[str]], block: ContentBlock
    ) -> re.Pattern[str] | None:
        """Return the first deny pattern matching any text the block carries, or ``None``."""
        if isinstance(block, ToolResultBlock):
            for inner in block.blocks:
                found = InputMessageScrubber._first_block_deny_match(patterns, inner)
                if found is not None:
                    return found
            return None
        for text in InputMessageScrubber._text_fields(block).values():
            found = InputMessageScrubber._first_deny_match(patterns, text)
            if found is not None:
                return found
        return None

    @staticmethod
    def _redact_block(patterns: Sequence[re.Pattern[str]], block: ContentBlock) -> ContentBlock:
        """Return ``block`` with PII redacted from every text it carries.

        Text, image alt text, audio transcripts, file names and (recursively)
        tool-result bodies are redacted; media sources are untouched. A block
        type this scrubber does not know is returned unchanged.
        """
        if isinstance(block, ToolResultBlock):
            inner = tuple(InputMessageScrubber._redact_block(patterns, b) for b in block.blocks)
            return block if inner == block.blocks else replace(block, blocks=inner)
        redact = InputMessageScrubber._redact_pii
        if isinstance(block, TextBlock):
            text = redact(patterns, block.text)
            return block if text == block.text else replace(block, text=text)
        if isinstance(block, ImageBlock) and block.alt_text:
            alt = redact(patterns, block.alt_text)
            return block if alt == block.alt_text else replace(block, alt_text=alt)
        if isinstance(block, AudioBlock) and block.transcript:
            transcript = redact(patterns, block.transcript)
            return (
                block if transcript == block.transcript else replace(block, transcript=transcript)
            )
        if isinstance(block, FileBlock) and block.filename:
            filename = redact(patterns, block.filename)
            return block if filename == block.filename else replace(block, filename=filename)
        return block

    @staticmethod
    def _first_deny_match(
        patterns: Sequence[re.Pattern[str]], content: str
    ) -> re.Pattern[str] | None:
        """Return the first deny pattern ``content`` matches, or ``None``."""
        for pattern in patterns:
            if pattern.search(content):
                return pattern
        return None

    @staticmethod
    def _redact_pii(patterns: Sequence[re.Pattern[str]], content: str) -> str:
        """Replace every PII pattern match in ``content`` with ``<redacted>``."""
        for pattern in patterns:
            content = pattern.sub("<redacted>", content)
        return content
