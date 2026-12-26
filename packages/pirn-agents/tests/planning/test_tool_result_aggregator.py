"""Unit tests for :class:`ToolResultAggregator`."""

from __future__ import annotations

import unittest

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.ok import Ok
from pirn.managers.exception_record import ExceptionRecord
from pirn.tapestry import Tapestry

from pirn_agents.planning.tool_result_aggregator import ToolResultAggregator
from pirn_agents.tools.tool_result import ToolResult


def _make_knot() -> ToolResultAggregator:
    @KnotFactory.knot
    async def _r() -> tuple:
        return ()

    with Tapestry():
        upstream = _r(_config=KnotConfig(id="r"))
        return ToolResultAggregator(results=upstream, _config=KnotConfig(id="agg"))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_aggregates_success_and_failure(self) -> None:
        k = _make_knot()
        out = await k.process(
            results=(
                ToolResult(call_id="a", outcome=Ok(value={"answer": 1})),
                ToolResult(
                    call_id="b",
                    outcome=Err(record=ExceptionRecord.for_knot("b", RuntimeError("boom"))),
                ),
            )
        )
        assert out["a"] == {"answer": 1}
        assert out["b"] == {"error": "RuntimeError: boom"}

    async def test_empty_results_returns_empty_dict(self) -> None:
        k = _make_knot()
        out = await k.process(results=())
        assert out == {}

    async def test_rejects_non_tool_result_entries(self) -> None:
        k = _make_knot()
        with self.assertRaises(TypeError):
            await k.process(results=("not-a-result",))  # pyright: ignore[reportArgumentType]  # strings instead of result objects: exercises the element type check
