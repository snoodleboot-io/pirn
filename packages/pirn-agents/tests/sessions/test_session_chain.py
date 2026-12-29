"""Unit tests for :class:`SessionChain` and :meth:`RunState.from_chain`.

Exercises real ``Tapestry.run()`` calls chained via ``_parent_run_id`` — the
actual mechanism ADR "agents speaks core" WS3 part 2 uses for a session — over
an ``InMemoryHistory``, rather than hand-building ``RunResult``s.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pirn.backends.base.data_store import DataStore
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.backends.in_memory.in_memory_history import InMemoryHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.nodes.source import Source
from pirn.tapestry import Tapestry

from pirn_agents.sessions.run_state import RunState
from pirn_agents.sessions.session_chain import SessionChain
from pirn_agents.sessions.session_message import SessionMessage
from pirn_agents.sessions.session_tool_result import SessionToolResult
from pirn_agents.sessions.turn_value_unavailable_error import TurnValueUnavailableError


class _MessageSource(Source):
    """Test turn knot: returns a canned session message under a fixed id."""

    def __init__(self, *, message: SessionMessage, _config: KnotConfig) -> None:
        super().__init__(_config=_config)
        self._mutable_message = message

    async def process(self, **_: Any) -> SessionMessage:
        return self._mutable_message


async def _run_turn(
    history: InMemoryHistory,
    *,
    session_id: str,
    previous_run_id: str | None,
    text: str,
    data_store: DataStore | None = None,
):
    message = SessionMessage(role="user", content=text)
    with Tapestry(history=history, data_store=data_store) as tapestry:
        _MessageSource(message=message, _config=KnotConfig(id="session_message"))
        result = await SessionChain.run_turn(
            tapestry,
            RunRequest(),
            session_id=session_id,
            previous_run_id=previous_run_id,
        )
    assert result.succeeded
    return result


class TestSessionChainRunTurn:
    async def test_stamps_session_id_into_a_declared_parameter(self) -> None:
        history = InMemoryHistory()
        with Tapestry(history=history) as tapestry:
            Parameter(name=SessionChain.session_id_parameter, type_=str)
            _MessageSource(
                message=SessionMessage(role="user", content="hi"),
                _config=KnotConfig(id="session_message"),
            )
            result = await SessionChain.run_turn(
                tapestry, RunRequest(), session_id="s1", previous_run_id=None
            )
        assert result.succeeded
        assert result.outputs[f"param:{SessionChain.session_id_parameter}"] == "s1"

    async def test_first_turn_has_no_parent(self) -> None:
        history = InMemoryHistory()
        result = await _run_turn(history, session_id="s1", previous_run_id=None, text="hi")
        assert result.parent_run_id is None
        assert result.parent_knot_id is None

    async def test_second_turn_chains_to_the_first(self) -> None:
        history = InMemoryHistory()
        first = await _run_turn(history, session_id="s1", previous_run_id=None, text="hi")
        second = await _run_turn(
            history, session_id="s1", previous_run_id=first.run_id, text="hello again"
        )
        assert second.parent_run_id == first.run_id
        assert second.parent_knot_id is None

    async def test_rejects_empty_session_id(self) -> None:
        history = InMemoryHistory()
        with Tapestry(history=history) as tapestry:
            _MessageSource(
                message=SessionMessage(role="user", content="hi"),
                _config=KnotConfig(id="session_message"),
            )
            try:
                await SessionChain.run_turn(
                    tapestry, RunRequest(), session_id="", previous_run_id=None
                )
            except ValueError:
                pass
            else:
                raise AssertionError("expected ValueError")


class TestSessionChainTurnsOf:
    async def test_returns_the_whole_chain_in_order(self) -> None:
        history = InMemoryHistory()
        first = await _run_turn(history, session_id="s1", previous_run_id=None, text="one")
        second = await _run_turn(history, session_id="s1", previous_run_id=first.run_id, text="two")
        third = await _run_turn(
            history, session_id="s1", previous_run_id=second.run_id, text="three"
        )

        chain = await SessionChain.turns_of(history, first.run_id)

        assert [run.run_id for run in chain] == [first.run_id, second.run_id, third.run_id]

    async def test_single_turn_session_is_a_chain_of_one(self) -> None:
        history = InMemoryHistory()
        first = await _run_turn(history, session_id="s1", previous_run_id=None, text="only")
        chain = await SessionChain.turns_of(history, first.run_id)
        assert [run.run_id for run in chain] == [first.run_id]

    async def test_unknown_root_raises_key_error(self) -> None:
        history = InMemoryHistory()
        try:
            await SessionChain.turns_of(history, "no-such-run")
        except KeyError:
            pass
        else:
            raise AssertionError("expected KeyError")


class TestRunStateFromChain:
    async def test_projects_messages_and_last_run_id(self) -> None:
        history = InMemoryHistory()
        data_store = InMemoryDataStore()
        first = await _run_turn(
            history, session_id="s1", previous_run_id=None, text="one", data_store=data_store
        )
        second = await _run_turn(
            history,
            session_id="s1",
            previous_run_id=first.run_id,
            text="two",
            data_store=data_store,
        )

        chain = await SessionChain.turns_of(history, first.run_id)
        state = await RunState.from_chain(session_id="s1", turns=chain, data_store=data_store)

        assert [m.content for m in state.messages] == ["one", "two"]
        assert all(isinstance(m, SessionMessage) for m in state.messages)
        assert state.last_run_id == second.run_id
        assert state.cursor.completed_steps == (first.run_id, second.run_id)

    async def test_reads_typed_values_from_the_store_not_from_outputs(self) -> None:
        # Arrange: a round-tripped history hands back outputs as hashes only
        # (PIR-904), with no store to read them through.
        history = InMemoryHistory(round_trip=True)
        data_store = InMemoryDataStore()
        first = await _run_turn(
            history, session_id="s1", previous_run_id=None, text="one", data_store=data_store
        )
        chain = await SessionChain.turns_of(history, first.run_id)
        assert chain[0].outputs.store is None
        assert chain[0].outputs.hash_of("session_message") is not None

        # Act
        state = await RunState.from_chain(session_id="s1", turns=chain, data_store=data_store)

        # Assert
        assert state.messages == (SessionMessage(role="user", content="one"),)

    async def test_a_value_missing_from_the_store_raises(self) -> None:
        history = InMemoryHistory()
        first = await _run_turn(
            history,
            session_id="s1",
            previous_run_id=None,
            text="one",
            data_store=InMemoryDataStore(),
        )
        chain = await SessionChain.turns_of(history, first.run_id)

        try:
            await RunState.from_chain(session_id="s1", turns=chain, data_store=InMemoryDataStore())
        except TurnValueUnavailableError as error:
            assert error.session_id == "s1"
            assert error.run_id == first.run_id
            assert error.knot_id == "session_message"
            assert isinstance(error, LookupError)
        else:
            raise AssertionError("expected TurnValueUnavailableError")

    async def test_empty_chain_projects_an_empty_state(self) -> None:
        state = await RunState.from_chain(session_id="s1", turns=[], data_store=InMemoryDataStore())
        assert state.messages == ()
        assert state.last_run_id is None

    async def test_turn_missing_the_message_key_contributes_nothing(self) -> None:
        now = datetime.now(UTC)
        turn = RunResult(
            run_id="run-1",
            terminals_requested=[],
            outputs={},
            started_at=now,
            finished_at=now,
            dispatcher="LocalDispatcher",
            parent_run_id=None,
            parent_knot_id=None,
            actor=None,
            trigger=None,
        )
        state = await RunState.from_chain(
            session_id="s1", turns=[turn], data_store=InMemoryDataStore()
        )
        assert state.messages == ()
        assert state.last_run_id == "run-1"


def _row(knot_id: str, outcome: str, output_hash: str | None) -> KnotLineage:
    return KnotLineage(
        run_id="run-1",
        knot_id=knot_id,
        knot_class="tests.Knot",
        knot_config_hash="c",
        output_hash=output_hash,
        outcome=outcome,
        dispatcher="LocalDispatcher",
    )


def _turn_with(*rows: KnotLineage) -> RunResult:
    now = datetime.now(UTC)
    return RunResult(
        run_id="run-1",
        terminals_requested=[],
        outputs={},
        lineage=list(rows),
        started_at=now,
        finished_at=now,
        dispatcher="LocalDispatcher",
    )


class TestRunStateFromChainRowOutcomes:
    """Only an ``ok`` row is read, and only a value of the expected type counts."""

    async def test_err_and_skipped_rows_are_never_read(self) -> None:
        # The hashes name nothing in the empty store: reading either would raise.
        turn = _turn_with(
            _row("session_message", "err", "sha256:absent-err"),
            _row("session_tool_result", "skipped", "sha256:absent-skip"),
            _row("session_plan_step", "skipped", None),
        )
        state = await RunState.from_chain(
            session_id="s1", turns=[turn], data_store=InMemoryDataStore()
        )
        assert state.messages == ()
        assert state.tool_results == ()
        assert state.plan == ()
        assert state.last_run_id == "run-1"

    async def test_a_wrong_typed_value_contributes_nothing(self) -> None:
        store = InMemoryDataStore()
        await store.put("sha256:int", 42)
        await store.put("sha256:message", SessionMessage(role="user", content="hi"))
        turn = _turn_with(
            _row("session_message", "ok", "sha256:int"),
            _row("session_tool_result", "ok", "sha256:message"),
            _row("session_plan_step", "ok", "sha256:message"),
        )
        state = await RunState.from_chain(session_id="s1", turns=[turn], data_store=store)
        assert state.messages == ()
        assert state.tool_results == ()
        assert state.plan == ()

    async def test_each_key_projects_its_typed_value(self) -> None:
        store = InMemoryDataStore()
        message = SessionMessage(role="user", content="hi")
        tool_result = SessionToolResult(call_id="c1", tool_name="search", output="found")
        await store.put("sha256:m", message)
        await store.put("sha256:t", tool_result)
        await store.put("sha256:p", "step-1")
        turn = _turn_with(
            _row("session_message", "ok", "sha256:m"),
            _row("session_tool_result", "ok", "sha256:t"),
            _row("session_plan_step", "ok", "sha256:p"),
        )
        state = await RunState.from_chain(session_id="s1", turns=[turn], data_store=store)
        assert state.messages == (message,)
        assert state.tool_results == (tool_result,)
        assert state.plan == ("step-1",)
        assert state.cursor.step_index == 1

    async def test_a_missing_value_reports_the_stores_detail(self) -> None:
        turn = _turn_with(_row("session_message", "ok", "sha256:gone"))
        try:
            await RunState.from_chain(session_id="s1", turns=[turn], data_store=InMemoryDataStore())
        except TurnValueUnavailableError as error:
            assert error.output_hash == "sha256:gone"
            assert error.detail is None or isinstance(error.detail, str)
            assert "sha256:gone" in str(error)
        else:
            raise AssertionError("expected TurnValueUnavailableError")
