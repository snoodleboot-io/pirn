"""End-to-end wiring of message-window knots through a real ``Tapestry`` (PIR-897).

Every knot that hands a message window to another does so as a
:class:`ConversationPayload`. These tests wire real producers into real
consumers and run the graph, so the engine's input validation — which a unit
test calling ``process()`` directly never exercises — sees each edge. Before
PIR-897 the consumers declared ``Sequence[AgentMessage]`` and every one of
these edges failed validation at run time.
"""

from __future__ import annotations

import unittest
from typing import Any

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.run_result import RunResult
from pirn.tapestry import Tapestry

from pirn_agents.context.token_count_knot import TokenCountKnot
from pirn_agents.context.token_counter import TokenCounter
from pirn_agents.input.context_builder import ContextBuilder
from pirn_agents.input.message_parser import MessageParser
from pirn_agents.memory.conversation_buffer import ConversationBuffer
from pirn_agents.memory.patterns.episodic_memory_pipeline import EpisodicMemoryPipeline
from pirn_agents.memory.patterns.semantic_memory_pipeline import SemanticMemoryPipeline
from pirn_agents.memory.patterns.session_summarizer import SessionSummarizer
from pirn_agents.memory.patterns.working_memory_pipeline import WorkingMemoryPipeline
from pirn_agents.specializations.conversation.conversation_memory_pruner import (
    ConversationMemoryPruner,
)
from pirn_agents.specializations.conversation.multi_turn_context_assembler import (
    MultiTurnContextAssembler,
)
from pirn_agents.specializations.guardrails.input_guardrail_check import InputGuardrailCheck
from pirn_agents.specializations.guardrails.input_message_scrubber import InputMessageScrubber
from pirn_agents.specializations.react.react_loop import ReActLoop
from pirn_agents.types.messaging.agent_message import AgentMessage
from pirn_agents.types.messaging.agent_response import AgentResponse
from pirn_agents.types.messaging.conversation_payload import ConversationPayload
from tests.conftest import StubMemoryStore
from tests.context._stubs import StubWordTokenEstimator
from tests.specializations.conftest import StubLLMProvider

_EMAIL = r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"


def _window(*contents: str, **frame: Any) -> ConversationPayload:
    """A window of alternating user/assistant turns under the given frame fields."""
    return ConversationPayload(
        tuple(
            AgentMessage(role="user" if index % 2 == 0 else "assistant", content=content)
            for index, content in enumerate(contents)
        ),
        **frame,
    )


def _seed(window: ConversationPayload) -> Parameter:
    """The window as an upstream graph node, so the consumer's input is a real edge."""
    return Parameter("window", ConversationPayload, default=window, _config=KnotConfig(id="window"))


def _assert_clean(run: RunResult) -> None:
    """Fail with the recorded exceptions if any knot of the run did not succeed."""
    assert run.succeeded, run.exceptions
    assert not run.exceptions, run.exceptions


class TestScrubberIntoPruner(unittest.IsolatedAsyncioTestCase):
    """The PIR-897 reproduction: ``InputMessageScrubber`` -> ``ConversationMemoryPruner``."""

    async def test_scrubbed_window_is_pruned_and_marked_truncated(self) -> None:
        # Arrange: 3 x 10 chars against a 20-char budget drops the oldest turn.
        window = _window("a" * 10, "b" * 10, "c" * 10, session_id="sess-1", turn_id="turn-7")
        with Tapestry() as tapestry:
            scrubbed = InputMessageScrubber(
                messages=_seed(window),
                deny_patterns=(),
                pii_patterns=(),
                _config=KnotConfig(id="scrub"),
            )
            ConversationMemoryPruner(
                messages=scrubbed, token_budget=20, _config=KnotConfig(id="prune")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        pruned = run.outputs["prune"]
        assert isinstance(pruned, ConversationPayload)
        assert [message.content for message in pruned.data] == ["b" * 10, "c" * 10]
        assert pruned.metadata.session_id == "sess-1"
        assert pruned.metadata.turn_id == "turn-7"
        assert pruned.metadata.truncated is True

    async def test_window_within_budget_is_not_marked_truncated(self) -> None:
        # Arrange
        window = _window("short", "also short", session_id="sess-1")
        with Tapestry() as tapestry:
            scrubbed = InputMessageScrubber(
                messages=_seed(window),
                deny_patterns=(),
                pii_patterns=(),
                _config=KnotConfig(id="scrub"),
            )
            ConversationMemoryPruner(
                messages=scrubbed, token_budget=1000, _config=KnotConfig(id="prune")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        pruned = run.outputs["prune"]
        assert len(pruned.data) == 2
        assert pruned.metadata.session_id == "sess-1"
        assert pruned.metadata.truncated is False

    async def test_an_upstream_truncation_mark_survives_a_knot_that_removes_nothing(self) -> None:
        # Arrange: the window arrives already truncated; the pruner drops nothing.
        window = _window("short", session_id="sess-1", truncated=True)
        with Tapestry() as tapestry:
            ConversationMemoryPruner(
                messages=_seed(window), token_budget=1000, _config=KnotConfig(id="prune")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        assert run.outputs["prune"].metadata.truncated is True


class TestPrunerIntoTokenCount(unittest.IsolatedAsyncioTestCase):
    """``ConversationMemoryPruner`` -> ``TokenCountKnot``."""

    async def test_counts_the_tokens_of_the_pruned_window(self) -> None:
        # Arrange: the 18-char budget keeps the last two turns (4 + 9 chars), 3 words.
        window = _window("one two three four", "five", "six seven")
        counter = TokenCounter(estimator=StubWordTokenEstimator(), per_message_overhead=0)
        with Tapestry() as tapestry:
            pruned = ConversationMemoryPruner(
                messages=_seed(window), token_budget=18, _config=KnotConfig(id="prune")
            )
            TokenCountKnot(counter=counter, messages=pruned, _config=KnotConfig(id="count"))

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        assert [message.content for message in run.outputs["prune"].data] == ["five", "six seven"]
        assert run.outputs["count"] == 3


class TestBufferIntoSummarizer(unittest.IsolatedAsyncioTestCase):
    """``ConversationBuffer`` -> ``SessionSummarizer``."""

    async def test_buffered_window_is_summarised_with_its_frame(self) -> None:
        # Arrange: three 2-word turns exceed a 3-word threshold, so the LLM summarises.
        history = _window("alpha beta", "gamma delta", session_id="sess-9", extra={"k": "v"})
        llm = StubLLMProvider(["the gist"])
        with Tapestry() as tapestry:
            buffered = ConversationBuffer(
                new_message=AgentMessage(role="user", content="epsilon zeta"),
                history=_seed(history),
                max_size=10,
                _config=KnotConfig(id="buffer"),
            )
            SessionSummarizer(
                messages=buffered, llm=llm, token_threshold=3, _config=KnotConfig(id="summ")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        buffered_out = run.outputs["buffer"]
        assert [message.content for message in buffered_out.data] == [
            "alpha beta",
            "gamma delta",
            "epsilon zeta",
        ]
        assert buffered_out.metadata.truncated is False
        summarised = run.outputs["summ"]
        assert isinstance(summarised, ConversationPayload)
        assert [message.content for message in summarised.data] == [
            "[Summary] the gist",
            "epsilon zeta",
        ]
        assert summarised.metadata.session_id == "sess-9"
        assert dict(summarised.metadata.extra) == {"k": "v"}
        assert summarised.metadata.truncated is True
        assert len(llm.calls) == 1

    async def test_a_buffer_that_rolls_a_message_off_marks_the_window_truncated(self) -> None:
        # Arrange: the summariser stays under its threshold and passes the window through.
        history = _window("alpha", "beta", session_id="sess-9")
        llm = StubLLMProvider([])
        with Tapestry() as tapestry:
            buffered = ConversationBuffer(
                new_message=AgentMessage(role="user", content="gamma"),
                history=_seed(history),
                max_size=2,
                _config=KnotConfig(id="buffer"),
            )
            SessionSummarizer(
                messages=buffered, llm=llm, token_threshold=100, _config=KnotConfig(id="summ")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        passed_through = run.outputs["summ"]
        assert [message.content for message in passed_through.data] == ["beta", "gamma"]
        assert passed_through.metadata.session_id == "sess-9"
        assert passed_through.metadata.truncated is True
        assert llm.calls == []

    async def test_a_buffer_with_no_history_starts_a_window(self) -> None:
        # Arrange
        with Tapestry() as tapestry:
            buffered = ConversationBuffer(
                new_message=AgentMessage(role="user", content="first"),
                _config=KnotConfig(id="buffer"),
            )
            ConversationMemoryPruner(
                messages=buffered, token_budget=1000, _config=KnotConfig(id="prune")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        assert [message.content for message in run.outputs["prune"].data] == ["first"]


class TestParserAndContextBuilderIntoScrubber(unittest.IsolatedAsyncioTestCase):
    """``MessageParser`` -> ``ContextBuilder`` -> ``InputMessageScrubber``."""

    async def test_parsed_input_is_scrubbed(self) -> None:
        # Arrange
        with Tapestry() as tapestry:
            raw = Parameter(
                "raw", str, default="mail me at me@example.com", _config=KnotConfig(id="raw")
            )
            parsed = MessageParser(raw_input=raw, _config=KnotConfig(id="parse"))
            context = ContextBuilder(
                messages=parsed, system_prompt="Be brief.", _config=KnotConfig(id="ctx")
            )
            InputMessageScrubber(
                messages=context,
                deny_patterns=(r"DROP TABLE",),
                pii_patterns=(_EMAIL,),
                _config=KnotConfig(id="scrub"),
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        scrubbed = run.outputs["scrub"]
        assert isinstance(scrubbed, ConversationPayload)
        assert [(message.role, message.content) for message in scrubbed.data] == [
            ("system", "Be brief."),
            ("user", "mail me at <redacted>"),
        ]

    async def test_parser_feeds_the_scrubber_directly(self) -> None:
        # Arrange
        with Tapestry() as tapestry:
            raw = Parameter("raw", str, default="hello", _config=KnotConfig(id="raw"))
            parsed = MessageParser(raw_input=raw, _config=KnotConfig(id="parse"))
            InputMessageScrubber(
                messages=parsed,
                deny_patterns=(),
                pii_patterns=(),
                _config=KnotConfig(id="scrub"),
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        assert [message.content for message in run.outputs["scrub"].data] == ["hello"]


class TestFrameCarriesThroughALongChain(unittest.IsolatedAsyncioTestCase):
    """A frame set upstream survives every window-to-window knot downstream."""

    async def test_session_survives_guardrail_buffer_pruner_and_assembler(self) -> None:
        # Arrange: guardrail (a SubTapestry) -> buffer -> pruner -> assembler.
        window = _window(
            "reach me at me@example.com",
            "noted",
            session_id="sess-42",
            turn_id="turn-3",
            extra={"intent": "contact"},
        )
        with Tapestry() as tapestry:
            guarded = InputGuardrailCheck(
                messages=_seed(window),
                deny_patterns=(r"DROP TABLE",),
                pii_patterns=(_EMAIL,),
                _config=KnotConfig(id="guard"),
            )
            buffered = ConversationBuffer(
                new_message=AgentMessage(role="user", content="thanks"),
                history=guarded,
                max_size=10,
                _config=KnotConfig(id="buffer"),
            )
            pruned = ConversationMemoryPruner(
                messages=buffered, token_budget=12, _config=KnotConfig(id="prune")
            )
            MultiTurnContextAssembler(
                messages=pruned, max_turns=5, max_tokens=100, _config=KnotConfig(id="assemble")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        guarded_out = run.outputs["guard"]
        assert guarded_out.data[0].content == "reach me at <redacted>"
        assert guarded_out.metadata.truncated is False
        for knot_id in ("guard", "buffer", "prune"):
            frame = run.outputs[knot_id].metadata
            assert frame.session_id == "sess-42", knot_id
            assert frame.turn_id == "turn-3", knot_id
            assert dict(frame.extra) == {"intent": "contact"}, knot_id
        assert run.outputs["prune"].metadata.truncated is True
        assert run.outputs["assemble"] == [
            {"role": "assistant", "content": "noted"},
            {"role": "user", "content": "thanks"},
        ]

    async def test_working_memory_window_names_its_session_downstream(self) -> None:
        # Arrange: the writer is a producer; it frames the window with its session.
        store = StubMemoryStore()
        with Tapestry() as tapestry:
            window = WorkingMemoryPipeline(
                new_message=AgentMessage(role="user", content="hello"),
                session_id="sess-7",
                store=store,
                _config=KnotConfig(id="working"),
            )
            ConversationMemoryPruner(
                messages=window, token_budget=1000, _config=KnotConfig(id="prune")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        pruned = run.outputs["prune"]
        assert [message.content for message in pruned.data] == ["hello"]
        assert pruned.metadata.session_id == "sess-7"
        assert pruned.metadata.truncated is False


class TestWindowIntoPipelines(unittest.IsolatedAsyncioTestCase):
    """An upstream window feeds the composed pipelines that take one."""

    async def test_parser_feeds_the_react_loop(self) -> None:
        # Arrange
        llm = StubLLMProvider(["Final Answer: 42"])
        with Tapestry() as tapestry:
            raw = Parameter("raw", str, default="what is it?", _config=KnotConfig(id="raw"))
            parsed = MessageParser(raw_input=raw, _config=KnotConfig(id="parse"))
            ReActLoop(
                messages=parsed,
                llm=llm,
                tools=(),
                max_iterations=2,
                _config=KnotConfig(id="react"),
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        response = run.outputs["react"]
        assert isinstance(response, AgentResponse)
        assert response.data == "42"

    async def test_scrubber_feeds_the_episodic_and_semantic_pipelines(self) -> None:
        # Arrange
        window = _window("water boils at 100C", "noted", session_id="sess-1")
        episodic_store = StubMemoryStore()
        semantic_store = StubMemoryStore()
        llm = StubLLMProvider(["- Water boils at 100C"])
        with Tapestry() as tapestry:
            scrubbed = InputMessageScrubber(
                messages=_seed(window),
                deny_patterns=(),
                pii_patterns=(),
                _config=KnotConfig(id="scrub"),
            )
            EpisodicMemoryPipeline(
                messages=scrubbed,
                session_id="sess-1",
                store=episodic_store,
                _config=KnotConfig(id="episode"),
            )
            SemanticMemoryPipeline(
                messages=scrubbed, llm=llm, store=semantic_store, _config=KnotConfig(id="facts")
            )

        # Act
        run = await tapestry.run(RunRequest())

        # Assert
        _assert_clean(run)
        key = run.outputs["episode"]
        assert isinstance(key, str)
        assert key.startswith("episode:sess-1:")
        episode = await episodic_store.retrieve(key)
        assert episode is not None
        assert [message["content"] for message in episode["messages"]] == [
            "water boils at 100C",
            "noted",
        ]
        assert run.outputs["facts"] == 1
        assert "user: water boils at 100C" in llm.calls[0][0]["content"]


class TestABareSequenceIsRejected(unittest.TestCase):
    """The replaced shape is gone: a bare list of messages is not a window."""

    def test_a_list_of_messages_fails_at_construction(self) -> None:
        # Arrange
        messages = [AgentMessage(role="user", content="hello")]

        # Act / Assert
        with Tapestry(), self.assertRaisesRegex(TypeError, "ConversationPayload"):
            ConversationMemoryPruner(
                messages=messages,  # pyright: ignore[reportArgumentType]  # bare list instead of ConversationPayload: pruner must reject
                token_budget=10,
                _config=KnotConfig(id="prune"),
            )


if __name__ == "__main__":
    unittest.main()
