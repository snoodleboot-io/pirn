"""Unit tests for :class:`WorkingMemoryWindowWriter`."""

from __future__ import annotations

import unittest
from collections.abc import Mapping
from typing import Any

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from pirn_agents.memory.patterns.working_memory_window_writer import (
    WorkingMemoryWindowWriter,
)
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.conftest import StubMemoryStore as DictMemoryStore
from tests.specializations.conftest import StubMemoryStore


class _TrackingStore(StubMemoryStore):
    def __init__(self, existing_messages=None):
        super().__init__(hits=[])
        self._existing = existing_messages
        self.stored: dict[str, Any] = {}

    async def retrieve(self, key: str) -> Mapping[str, Any] | None:
        if self._existing is not None:
            return {"messages": self._existing}
        return None

    async def store(self, key: str, value: Mapping[str, Any]) -> None:
        self.stored[key] = dict(value)


def _msg(content: str) -> AgentMessage:
    return AgentMessage(role="user", content=content)


def _make_knot() -> WorkingMemoryWindowWriter:
    with Tapestry():
        return WorkingMemoryWindowWriter(
            new_message=_msg("hi"),
            session_id="s0",
            store=_TrackingStore(),
            max_size=10,
            _config=KnotConfig(id="wmww"),
        )


class TestWorkingMemoryWindowWriterProcess(unittest.IsolatedAsyncioTestCase):
    async def test_appends_message_to_empty_window(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        msg = _msg("first message")
        window = await k.process(new_message=msg, session_id="s1", store=store, max_size=10)
        assert isinstance(window, ConversationPayload)
        assert len(window.data) == 1
        assert window.data[0].content == "first message"

    async def test_trims_to_max_size(self) -> None:
        k = _make_knot()
        existing = [_msg(f"old-{i}") for i in range(5)]
        store = _TrackingStore(existing_messages=existing)
        window = await k.process(new_message=_msg("new"), session_id="s1", store=store, max_size=3)
        assert isinstance(window, ConversationPayload)
        assert len(window.data) == 3
        assert window.data[-1].content == "new"

    async def test_rejects_non_agent_message(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        result = await k(
            {"new_message": "not-a-message", "session_id": "s1", "store": store, "max_size": 5}
        )
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_rejects_non_memory_store(self) -> None:
        k = _make_knot()
        result = await k(
            {"new_message": _msg("hi"), "session_id": "s1", "store": "bad", "max_size": 5}
        )
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_rejects_empty_session_id(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        with self.assertRaises(ValueError):
            await k.process(new_message=_msg("hi"), session_id="", store=store, max_size=5)

    async def test_rejects_non_positive_max_size(self) -> None:
        k = _make_knot()
        store = _TrackingStore()
        with self.assertRaises(ValueError):
            await k.process(new_message=_msg("hi"), session_id="s1", store=store, max_size=0)


class TestWorkingMemoryWindowWriterFrame(unittest.IsolatedAsyncioTestCase):
    """The returned window names its session and says whether it was ever trimmed (PIR-897)."""

    async def test_frame_names_the_session_and_starts_untruncated(self) -> None:
        # Arrange
        k = _make_knot()
        store = DictMemoryStore()

        # Act
        window = await k.process(new_message=_msg("a"), session_id="s1", store=store, max_size=2)

        # Assert
        assert window.metadata.session_id == "s1"
        assert window.metadata.truncated is False

    async def test_truncated_stays_set_after_the_write_that_evicted(self) -> None:
        # Arrange: the third write evicts; the fourth evicts again; a later
        # write under a larger window evicts nothing but the session's window
        # has still lost messages.
        k = _make_knot()
        store = DictMemoryStore()
        await k.process(new_message=_msg("a"), session_id="s1", store=store, max_size=2)
        second = await k.process(new_message=_msg("b"), session_id="s1", store=store, max_size=2)

        # Act
        third = await k.process(new_message=_msg("c"), session_id="s1", store=store, max_size=2)
        later = await k.process(new_message=_msg("d"), session_id="s1", store=store, max_size=10)

        # Assert
        assert second.metadata.truncated is False
        assert third.metadata.truncated is True
        assert [message.content for message in later.data] == ["b", "c", "d"]
        assert later.metadata.truncated is True
