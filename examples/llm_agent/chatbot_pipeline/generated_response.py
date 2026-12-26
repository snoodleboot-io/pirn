"""``GeneratedResponse`` — the raw assistant response from the LLM.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class GeneratedResponse:
    """The raw assistant response from the LLM."""

    text: str
    model: str
    tokens_used: int
    finish_reason: str
