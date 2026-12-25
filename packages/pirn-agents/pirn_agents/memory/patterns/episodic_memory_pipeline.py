"""``EpisodicMemoryPipeline`` — store a conversation episode.

A :class:`SubTapestry` that wraps :class:`EpisodicEpisodeWriter` so
agent flows can persist per-session conversational episodes via a
single composed knot. The pipeline returns the storage key the
episode was written under.

Algorithm
---------
1. Validate inputs.
2. Construct an inner Tapestry with :class:`EpisodicEpisodeWriter`.
3. Run the inner tapestry via ``self._run_inner(inner)``.
4. Extract and return the episode key from the result.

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
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_agents.memory.patterns.episodic_episode_writer import (
    EpisodicEpisodeWriter,
)
from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class EpisodicMemoryPipeline(SubTapestry):
    """Persists per-conversation episodes keyed by ``session_id``."""

    def __init__(
        self,
        *,
        messages: Knot | ConversationPayload,
        session_id: Knot | str,
        store: Knot | MemoryStore,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            messages=messages, session_id=session_id, store=store, _config=_config, **kwargs
        )

    async def process(
        self,
        messages: ConversationPayload,
        session_id: str,
        store: MemoryStore,
        **_: Any,
    ) -> Any:
        """Store the conversation messages as a new episode and return the episode storage key.

        Args:
            messages: The conversation window forming the episode to persist.
            session_id: Non-empty string identifying the session.
            store: The MemoryStore to write the episode into.

        Returns:
            The storage key under which the episode was persisted.

        Raises:
            TypeError: If messages is not a ConversationPayload.
            ValueError: If session_id is not a non-empty string.
            RuntimeError: If the inner writer does not return a key.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "EpisodicMemoryPipeline: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        if not isinstance(session_id, str) or not session_id:
            raise ValueError(
                f"EpisodicMemoryPipeline: session_id must be a non-empty string, got {session_id!r}"
            )
        return EpisodicEpisodeWriter(
            messages=messages,
            session_id=session_id,
            store=store,
            _config=KnotConfig(id="write_episode"),
        )
