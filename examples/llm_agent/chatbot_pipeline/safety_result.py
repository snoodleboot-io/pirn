"""``SafetyResult`` — the outcome of the safety / moderation check.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class SafetyResult:
    """The outcome of the safety / moderation check."""

    safe: bool
    reason: str | None = None
