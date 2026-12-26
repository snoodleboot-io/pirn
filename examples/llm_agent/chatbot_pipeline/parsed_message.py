"""``ParsedMessage`` — a normalised incoming message.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class ParsedMessage:
    """A normalised incoming message."""

    text: str
    user_id: str
    session_id: str
    turn_number: int
