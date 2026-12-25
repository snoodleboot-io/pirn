"""``WorkingMemoryWindowWriter`` — sliding-window write to a MemoryStore.

Inner stage knot used by :class:`WorkingMemoryPipeline`. Reads the
existing window stored under ``"working:<session_id>"`` (if any),
appends ``new_message``, trims to ``max_size`` items, and writes the
result back. Returns a ``ConversationPayload`` whose data is the trimmed tuple of
messages and whose frame names the session and says whether the window has
ever been trimmed.

Algorithm
---------
1. Validate inputs.
2. Retrieve existing window from ``store`` under key ``working:<session_id>``.
3. Append ``new_message``; trim to the last ``max_size`` elements.
4. Persist the updated window, with a ``truncated`` flag that stays set once
   any message has been evicted, and return it as a ``ConversationPayload``
   framed with ``session_id`` and that flag.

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

from pirn_agents._internal.json_shape import JsonShape
from pirn_agents.memory.memory_writer_base import MemoryWriterBase
from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


class WorkingMemoryWindowWriter(MemoryWriterBase):
    """Maintains a per-session sliding window in a :class:`MemoryStore`."""

    def __init__(
        self,
        *,
        new_message: Knot | AgentMessage,
        session_id: Knot | str,
        store: Knot | MemoryStore,
        max_size: Knot | int = 20,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            new_message=new_message,
            session_id=session_id,
            store=store,
            max_size=max_size,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        new_message: AgentMessage,
        session_id: str,
        store: MemoryStore,
        max_size: int = 20,
        **_: Any,
    ) -> ConversationPayload:
        """Append new_message to the stored session window, trim to max_size, persist, and return the window.

        Args:
            new_message: The message to append to the session window.
            session_id: Non-empty string identifying the session.
            store: The MemoryStore for reading and writing the window.
            max_size: Maximum number of messages to retain in the window.

        Returns:
            A ConversationPayload whose data is the tuple of the most recent AgentMessage
            entries after trimming to max_size (data plus a ConversationFrame; ADR
            agents-speaks-core WS6b; PIR-874). Its frame carries ``session_id`` and
            ``truncated``, which is ``True`` once this or an earlier write to the session
            evicted a message (PIR-897).

        Raises:
            ValueError: If session_id is not a non-empty string or max_size is not a positive int.
        """
        if not isinstance(session_id, str) or not session_id:
            raise ValueError(
                "WorkingMemoryWindowWriter: session_id must be a non-empty "
                f"string, got {session_id!r}"
            )
        if not isinstance(max_size, int) or max_size <= 0:
            raise ValueError(
                f"WorkingMemoryWindowWriter: max_size must be a positive int, got {max_size!r}"
            )
        key = f"working:{session_id}"
        existing = await store.retrieve(key)
        prior: tuple[AgentMessage, ...] = ()
        truncated = False
        if existing is not None:
            truncated = existing.get("truncated") is True
            stored = existing.get("messages")
            if JsonShape.is_list_or_tuple(stored):
                collected: list[AgentMessage] = []
                for entry in stored:
                    if isinstance(entry, AgentMessage):
                        collected.append(entry)
                prior = tuple(collected)
        combined: tuple[AgentMessage, ...] = (*prior, new_message)
        if len(combined) > max_size:
            combined = combined[-max_size:]
            truncated = True
        await store.store(
            key,
            {"session_id": session_id, "messages": list(combined), "truncated": truncated},
        )
        return ConversationPayload(combined, session_id=session_id, truncated=truncated)
