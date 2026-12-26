"""Unit tests for :class:`OutputParser`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.tapestry import Tapestry

from pirn_agents.generation.output_parser import OutputParser
from pirn_agents.types.messaging.agent_response import AgentResponse


def _make_knot() -> OutputParser:
    @KnotFactory.knot
    async def _r() -> dict:
        return {"content": "x"}

    with Tapestry():
        upstream = _r(_config=KnotConfig(id="raw"))
        return OutputParser(response=upstream, _config=KnotConfig(id="p"))


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_parses_string_content(self) -> None:
        k = _make_knot()
        response: AgentResponse = await k.process(
            response={"content": "all good", "stop_reason": "stop"},
        )
        assert response.data == "all good"
        assert response.metadata.finish_reason == "stop"
        assert response.metadata.tool_calls == ()

    async def test_parses_block_content_with_tool_use(self) -> None:
        k = _make_knot()
        response: AgentResponse = await k.process(
            response={
                "content": [
                    {"type": "text", "text": "hello "},
                    {"type": "text", "text": "world"},
                    {
                        "type": "tool_use",
                        "id": "call-1",
                        "name": "search",
                        "input": {"q": "x"},
                    },
                ],
                "stop_reason": "tool_use",
                "usage": {"input_tokens": 7, "output_tokens": 3},
            }
        )
        assert response.data == "hello world"
        assert response.metadata.finish_reason == "tool_use"
        assert len(response.metadata.tool_calls) == 1
        assert response.metadata.tool_calls[0].tool_name == "search"
        assert response.metadata.usage["input_tokens"] == 7

    async def test_rejects_unrecognised_shape(self) -> None:
        k = _make_knot()
        with self.assertRaises(ValueError):
            await k.process(response={"foo": "bar"})

    async def test_rejects_non_mapping(self) -> None:
        k = _make_knot()
        with self.assertRaises(TypeError):
            await k.process(response="not a mapping")  # pyright: ignore[reportArgumentType]  # string instead of mapping: exercises the response type check
