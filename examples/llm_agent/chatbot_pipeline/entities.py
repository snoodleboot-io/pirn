"""``Entities`` — named entities extracted from a message.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class Entities:
    """Named entities extracted from a message."""

    items: list[dict]  # [{"type": "PRODUCT", "value": "Pro plan"}, ...]
