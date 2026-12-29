"""Agents values through a persistent history: recorded, read back, replayed, resumed (PIR-878).

``ConversationPayload`` used to fail ``SQLiteHistory.record_run`` outright (and
DuckDB's), after the run's work was done. ``RunState.from_chain`` used to read
``turn.outputs``, which a persistent history hands back as an audit view, so a
resumed session silently lost every message. Each test here records against a
SQLite file and a ``LocalDiskDataStore`` directory, then reopens both as fresh
objects — what a new process would see — before reading anything back.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.nodes.source import Source
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry

from pirn_agents.sessions.run_resumer import RunResumer
from pirn_agents.sessions.run_state import RunState
from pirn_agents.sessions.session_chain import SessionChain
from pirn_agents.sessions.session_message import SessionMessage
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.conversation_payload import ConversationPayload


@KnotFactory.knot
async def _converse(x: int) -> ConversationPayload:
    return ConversationPayload(
        (AgentMessage(role="user", content=f"hi {x}"),), session_id="conversation"
    )


class _MessageSource(Source):
    """A turn knot that emits one canned ``SessionMessage``."""

    def __init__(self, *, message: SessionMessage, _config: KnotConfig) -> None:
        super().__init__(_config=_config)
        self._mutable_message = message

    async def process(self, **_: Any) -> SessionMessage:
        return self._mutable_message


class _Stores:
    """A SQLite history file and a value directory, reopenable as fresh objects."""

    def __init__(self, root: Path) -> None:
        self._db = str(root / "history.db")
        self._values = root / "values"
        self._open: list[SQLiteHistory] = []

    def open(self) -> tuple[SQLiteHistory, LocalDiskDataStore]:
        history = SQLiteHistory(path=self._db)
        self._open.append(history)
        return history, LocalDiskDataStore(self._values, allow_unsigned=True)

    def close(self) -> None:
        for history in self._open:
            history.close()


@pytest.fixture
def stores(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("PIRN_ALLOW_UNSIGNED", "1")
    opened = _Stores(tmp_path)
    yield opened
    opened.close()


def _conversation_tapestry(history: SQLiteHistory, data_store: LocalDiskDataStore) -> Tapestry:
    with Tapestry(history=history, data_store=data_store) as tapestry:
        x = Parameter("x", int, _config=KnotConfig(id="x"))
        _converse(x=x, _config=KnotConfig(id="conversation"))
    return tapestry


class TestConversationPayloadThroughSQLite:
    async def test_records_reads_back_as_audit_view_and_replays_typed(
        self, stores: _Stores
    ) -> None:
        # Arrange — record.
        history, data_store = stores.open()
        live = await _conversation_tapestry(history, data_store).run(
            RunRequest(parameters={"x": 1})
        )
        assert live.succeeded, live.exceptions

        # Act — reopen as a new process would, read back, and replay.
        history, data_store = stores.open()
        back = await history.get_run(live.run_id)
        session = await ReplaySession.from_history(history=history, run_id=live.run_id)
        replayed = await _conversation_tapestry(history, data_store).run(
            RunRequest(parameters={"x": 1}), replay=session
        )

        # Assert — history holds the output hash (PIR-904); the typed value
        # comes from the store, and replay serves it too.
        assert back is not None
        assert back.outputs.output_hashes == live.outputs.output_hashes
        stored = back.reading_values_from(data_store).outputs["conversation"]
        assert isinstance(stored, ConversationPayload)
        assert stored.metadata.session_id == "conversation"
        assert replayed.succeeded, replayed.exceptions
        value = replayed.outputs["conversation"]
        assert isinstance(value, ConversationPayload)
        assert [message.content for message in value.data] == ["hi 1"]


class TestResumeFromSQLite:
    async def _turn(
        self,
        stores: _Stores,
        *,
        text: str,
        session_id: str,
        previous_run_id: str | None,
    ) -> str:
        history, data_store = stores.open()
        with Tapestry(history=history, data_store=data_store) as tapestry:
            _MessageSource(
                message=SessionMessage(role="user", content=text),
                _config=KnotConfig(id=RunState.default_message_output_key),
            )
        request = RunRequest(run_id=session_id) if previous_run_id is None else RunRequest()
        result = await SessionChain.run_turn(
            tapestry, request, session_id=session_id, previous_run_id=previous_run_id
        )
        assert result.succeeded, result.exceptions
        return result.run_id

    async def test_run_resumer_returns_typed_session_messages(self, stores: _Stores) -> None:
        # Arrange — two turns, each from its own freshly opened stores.
        first = await self._turn(stores, text="one", session_id="s1", previous_run_id=None)
        await self._turn(stores, text="two", session_id="s1", previous_run_id=first)

        # Act
        history, data_store = stores.open()
        resumer = RunResumer(
            history=history, data_store=data_store, session_id="s1", _config=KnotConfig(id="r")
        )
        resumed = await resumer.process(history=history, data_store=data_store, session_id="s1")

        # Assert
        state = resumed.data
        assert isinstance(state, RunState)
        assert resumed.metadata.turn_count == 2
        assert state.messages == (
            SessionMessage(role="user", content="one"),
            SessionMessage(role="user", content="two"),
        )
