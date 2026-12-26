"""``RetrievedContext`` — knowledge-base excerpts retrieved for a query.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

from dataclasses import dataclass


@dataclass
class RetrievedContext:
    """Knowledge-base excerpts retrieved for a query."""

    chunks: list[str]  # relevant knowledge-base excerpts
    source_ids: list[str]
