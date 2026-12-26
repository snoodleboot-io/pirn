"""``PostProcessedResponse`` — the final response text with citations appended.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class PostProcessedResponse:
    """The final response text with citations appended."""

    text: str
    citations: list[str]
