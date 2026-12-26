"""``EpisodicEpisodeWriter`` — persist a conversation window as one episode.

Inner stage knot used by :class:`EpisodicMemoryPipeline`. Serialises
the messages of the supplied ``ConversationPayload`` into a payload mapping and
calls :meth:`MemoryStore.store` under a key of the form
``"episode:<session_id>:<created_at_iso>"``. The created-at value of
the most recent message is used for the timestamp slot so the key is
deterministic for a given conversation tail.

Algorithm
---------
1. Validate every element of ``messages`` is an :class:`AgentMessage`.
2. Derive the timestamp from the last message's ``created_at`` field,
   falling back to ``datetime.now(UTC)`` for empty sequences.
3. Compose the key ``episode:<session_id>:<timestamp_iso>``.
4. Call ``store.store(key, payload)`` and return the key.

Math
----
No mathematical operations.

References
----------
None.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pydantic import TypeAdapter

from pirn_agents.memory.memory_writer_base import MemoryWriterBase
from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class EpisodicEpisodeWriter(MemoryWriterBase):
    """Writes one conversational episode to a :class:`MemoryStore`."""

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
    ) -> str:
        """Serialize the conversation window as an episode and persist it, returning the storage key.

        Args:
            messages: The conversation window forming this episode.
            session_id: Non-empty string identifying the session.
            store: The MemoryStore to write the episode into.

        Returns:
            The storage key under which the episode was persisted.

        Raises:
            TypeError: If messages is not a ConversationPayload, store is not a MemoryStore,
                or any message element is not an AgentMessage.
            ValueError: If session_id is not a non-empty string.
        """
        if not isinstance(messages, ConversationPayload):
            raise TypeError(
                "EpisodicEpisodeWriter: messages must be a ConversationPayload, "
                f"got {type(messages).__name__}"
            )
        if not isinstance(session_id, str) or not session_id:
            raise ValueError(
                f"EpisodicEpisodeWriter: session_id must be a non-empty string, got {session_id!r}"
            )
        message_tuple = messages.data
        for index, candidate in enumerate(message_tuple):
            if not isinstance(candidate, AgentMessage):
                raise TypeError(
                    f"EpisodicEpisodeWriter: messages[{index}] must be an "
                    f"AgentMessage, got {type(candidate).__name__}"
                )
        if message_tuple:
            timestamp = message_tuple[-1].created_at
        else:
            timestamp = datetime.now(UTC)
        key = f"episode:{session_id}:{timestamp.isoformat()}"
        payload: dict[str, Any] = {
            "session_id": session_id,
            "created_at": timestamp.isoformat(),
            # The opaque-value serialiser PirnOpaqueValue declares: each
            # message's audit form, through pydantic's public dump.
            "messages": TypeAdapter(list[AgentMessage]).dump_python(list(message_tuple)),
        }
        await store.store(key, payload)
        return key
