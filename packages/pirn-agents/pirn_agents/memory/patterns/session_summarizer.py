"""``SessionSummarizer`` — compress conversation history when it exceeds a token threshold.

Counts approximate tokens in the conversation history. When the total
exceeds ``token_threshold``, calls the LLM to produce a condensed summary
and returns a replacement window derived from the incoming
``ConversationPayload`` with ``truncated`` set. Otherwise returns the
incoming payload unchanged.

Algorithm
---------
1. Validate inputs.
2. Count approximate tokens as the sum of word-count per message.
3. If total <= token_threshold, return the incoming payload unchanged.
4. Otherwise call LLM with a summarization prompt.
5. Return ``(summary_message, last_original_message)`` derived from the
   incoming payload, so its ``ConversationFrame`` is carried forward, with
   ``truncated=True``.

Math:
    Approximate token count is the sum of each message's whitespace-split
    word count:

    $$
    \\text{total\\_tokens} = \\sum_{m \\in \\text{messages}} \\text{len}(\\text{split}(m.\\text{content}))
    $$

    $$
    \\text{compress} = \\text{total\\_tokens} > \\text{token\\_threshold}
    $$

References
----------
None.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.agent.recorded_llm_call import RecordedLlmCall
from pirn_agents.llm.llm_provider import LLMProvider
from pirn_agents.prompt.prompt_binding import PromptBinding
from pirn_agents.specializations.llm_response_text import LlmResponseText
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class SessionSummarizer(Knot):
    """Compress messages via LLM when they exceed the token threshold."""

    _summary_prompt: ClassVar[PromptBinding] = PromptBinding(
        name="memory.patterns.session_summarizer.summary_prompt",
        default=(
            "Summarize the following conversation concisely, preserving "
            "all key facts, decisions, and context needed for the agent "
            "to continue.\n\n"
            "{{ conversation }}"
        ),
    )

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        llm: Knot | LLMProvider,
        token_threshold: Knot | int = 2000,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            messages=messages,
            llm=llm,
            token_threshold=token_threshold,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        messages: ConversationPayload,
        llm: LLMProvider,
        token_threshold: int = 2000,
        **_: Any,
    ) -> ConversationPayload:
        """Compress conversation history if it exceeds the token threshold.

        Args:
            messages: The conversation window to evaluate and possibly compress.
            llm: The LLMProvider used to produce the summary.
            token_threshold: Positive int; only compress when token count exceeds this value.

        Returns:
            ``messages`` itself if under threshold; otherwise ``messages`` derived with a
            summary message followed by only the most recent original message. The
            incoming ``ConversationFrame`` is carried forward (ADR agents-speaks-core
            WS6b; PIR-874, PIR-897) and ``truncated`` is ``True`` on a compressed window.
            ``token_count`` is carried forward untouched: the threshold here is a
            word-count proxy, not a token count.

        Raises:
            TypeError: If messages is not a ConversationPayload, llm is not an LLMProvider,
                or any message is not an AgentMessage.
            ValueError: If token_threshold is not a positive int.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "SessionSummarizer: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        if not isinstance(token_threshold, int) or token_threshold <= 0:
            raise ValueError(
                "SessionSummarizer: token_threshold must be a positive int, "
                f"got {token_threshold!r}"
            )
        message_list = messages.data
        for index, msg in enumerate(message_list):
            if not isinstance(msg, AgentMessage):
                raise TypeError(
                    f"SessionSummarizer: messages[{index}] must be an "
                    f"AgentMessage, got {type(msg).__name__}"
                )
        total_tokens = sum(len(msg.content.split()) for msg in message_list)
        if total_tokens <= token_threshold:
            return messages

        rendered = "\n".join(f"{m.role}: {m.content}" for m in message_list)
        summary_prompt = type(self)._summary_prompt.render(
            {"conversation": rendered},
        )
        raw = await RecordedLlmCall.chat(
            knot_id=self.knot_id,
            llm=llm,
            messages=({"role": "user", "content": summary_prompt},),
        )
        summary_text = LlmResponseText().extract(raw)
        summary_msg = AgentMessage(role="system", content=f"[Summary] {summary_text}")
        if message_list:
            return messages.derive((summary_msg, message_list[-1]), truncated=True)
        return messages.derive((summary_msg,), truncated=True)
