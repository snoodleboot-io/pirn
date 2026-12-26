"""``Intent`` — the classified intent of a message.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class Intent:
    """The classified intent of a message."""

    label: str  # e.g. "question", "command", "chitchat", "complaint"
    confidence: float
