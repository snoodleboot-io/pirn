"""Tests for :class:`ReWooSynthesizer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.ok import Ok
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.specializations.rewoo.rewoo_result import ReWooResult
from pirn_agents.specializations.rewoo.rewoo_synthesizer import ReWooSynthesizer
from pirn_agents.tools.tool_call import ToolCall
from pirn_agents.tools.tool_call_batch import ToolCallBatch
from pirn_agents.tools.tool_result import ToolResult
from pirn_agents.tools.tool_result_batch import ToolResultBatch
from tests.specializations.conftest import StubLLMProvider


def _plan() -> ToolCallBatch:
    return ToolCallBatch(
        (
            ToolCall(tool_name="search", arguments={"input": "q"}, call_id="c0"),
            ToolCall(tool_name="calc", arguments={"input": "2+2"}, call_id="c1"),
        )
    )


def _results() -> ToolResultBatch:
    return ToolResultBatch(
        (
            ToolResult(call_id="c0", outcome=Ok(value="hit")),
            ToolResult(call_id="c1", outcome=Ok(value=4)),
        ),
        max_concurrency=8,
        timeout=None,
    )


class TestReWooSynthesizerProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_typed_result_with_answer_plan_and_results(self) -> None:
        llm = StubLLMProvider(["the final answer"])
        with Tapestry() as t:
            ReWooSynthesizer(
                goal="solve",
                plan=_plan(),
                results=_results(),
                llm=llm,
                _config=KnotConfig(id="synth"),
            )
        run = await t.run(RunRequest())
        assert run.succeeded
        out = run.outputs["synth"]
        assert isinstance(out, ReWooResult)
        assert out.data == "the final answer"
        assert len(out.metadata.plan) == 2
        assert len(out.metadata.results) == 2

    async def test_evidence_contains_tool_results(self) -> None:
        llm = StubLLMProvider(["done"])
        with Tapestry() as t:
            ReWooSynthesizer(
                goal="solve",
                plan=_plan(),
                results=_results(),
                llm=llm,
                _config=KnotConfig(id="synth"),
            )
        await t.run(RunRequest())
        user_content = llm.calls[0][-1]["content"]
        assert "search" in user_content
        assert "'hit'" in user_content

    async def test_single_llm_round_trip(self) -> None:
        llm = StubLLMProvider(["x"])
        with Tapestry() as t:
            ReWooSynthesizer(
                goal="g",
                plan=_plan(),
                results=_results(),
                llm=llm,
                _config=KnotConfig(id="synth"),
            )
        await t.run(RunRequest())
        assert len(llm.calls) == 1

    async def test_rejects_non_tool_call_plan(self) -> None:
        llm = StubLLMProvider(["x"])
        with Tapestry():
            knot = ReWooSynthesizer.__new__(ReWooSynthesizer)
            object.__setattr__(knot, "_config", KnotConfig(id="synth"))
        bad_plan = ToolCallBatch(())
        bad_plan._data = ("bad",)  # pyright: ignore[reportAttributeAccessIssue]  # private payload swapped to bad value: process must reject
        with self.assertRaises(TypeError):
            await knot.process(goal="g", plan=bad_plan, results=_results(), llm=llm)

    async def test_rejects_bare_tuple_plan(self) -> None:
        llm = StubLLMProvider(["x"])
        with Tapestry():
            knot = ReWooSynthesizer.__new__(ReWooSynthesizer)
            object.__setattr__(knot, "_config", KnotConfig(id="synth"))
        with self.assertRaises(TypeError):
            await knot.process(goal="g", plan=tuple(_plan().data), results=_results(), llm=llm)  # pyright: ignore[reportArgumentType]  # tuple instead of plan object: exercises the plan type check

    async def test_rejects_bare_tuple_results(self) -> None:
        llm = StubLLMProvider(["x"])
        with Tapestry():
            knot = ReWooSynthesizer.__new__(ReWooSynthesizer)
            object.__setattr__(knot, "_config", KnotConfig(id="synth"))
        with self.assertRaises(TypeError):
            await knot.process(goal="g", plan=_plan(), results=_results().data, llm=llm)  # pyright: ignore[reportArgumentType]  # raw data instead of results object: exercises the type check
