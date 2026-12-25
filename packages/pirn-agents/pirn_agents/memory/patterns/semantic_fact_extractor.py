"""``SemanticFactExtractor`` — extract discrete factual claims via an LLM.

Inner stage knot used by :class:`SemanticMemoryPipeline`. Renders the
trailing conversation as a single user prompt prefixed with the
caller-supplied ``fact_extraction_prompt``, parses the LLM's reply into
a list of facts (one per non-empty line, with leading list markers
stripped), and returns the extracted facts.

Algorithm
---------
1. Validate inputs.
2. Render messages as ``role: content`` lines.
3. Prepend ``fact_extraction_prompt`` and call the LLM.
4. Parse the reply line-by-line, stripping list markers.
5. Return the list of non-empty fact strings.

Math
----
No mathematical operations.

References
----------
None.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.agent.recorded_llm_call import RecordedLlmCall
from pirn_agents.llm.llm_provider import LLMProvider
from pirn_agents.specializations.llm_response_text import LlmResponseText
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class SemanticFactExtractor(Knot):
    """Calls an :class:`LLMProvider` and parses out a list of fact strings."""

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        llm: Knot | LLMProvider,
        fact_extraction_prompt: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            messages=messages,
            llm=llm,
            fact_extraction_prompt=fact_extraction_prompt,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        messages: ConversationPayload,
        llm: LLMProvider,
        fact_extraction_prompt: str,
        **_: Any,
    ) -> list[str]:
        """Ask the LLM to extract factual claims from the conversation and return them as a list.

        Args:
            messages: The conversation window to analyse.
            llm: The LLMProvider to query for fact extraction.
            fact_extraction_prompt: Non-empty prompt string prefixed to the conversation.

        Returns:
            A list of factual claim strings extracted from the conversation.

        Raises:
            TypeError: If messages is not a ConversationPayload.
            ValueError: If fact_extraction_prompt is not a non-empty string.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "SemanticFactExtractor: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        if not isinstance(fact_extraction_prompt, str) or not fact_extraction_prompt:
            raise ValueError(
                "SemanticFactExtractor: fact_extraction_prompt must be a non-empty string"
            )
        rendered = "\n".join(f"{m.role}: {m.content}" for m in messages.data)
        prompt = (
            f"{fact_extraction_prompt}\n\nConversation:\n{rendered}\n\nReturn one fact per line."
        )
        raw = await RecordedLlmCall.chat(
            knot_id=self.knot_id,
            llm=llm,
            messages=({"role": "user", "content": prompt},),
        )
        text = LlmResponseText().extract(raw)
        facts: list[str] = []
        for raw_line in text.splitlines():
            cleaned = raw_line.strip()
            if not cleaned:
                continue
            for marker in ("- ", "* ", "• "):
                if cleaned.startswith(marker):
                    cleaned = cleaned[len(marker) :].strip()
                    break
            if cleaned[:2].isdigit() and cleaned[:3].endswith("."):
                cleaned = cleaned[3:].strip()
            elif cleaned[:1].isdigit() and cleaned[:2].endswith("."):
                cleaned = cleaned[2:].strip()
            if cleaned:
                facts.append(cleaned)
        return facts
