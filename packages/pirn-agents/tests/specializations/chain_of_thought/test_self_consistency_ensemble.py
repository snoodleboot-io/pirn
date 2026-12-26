"""Unit tests for :class:`SelfConsistencyEnsemble`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.specializations.chain_of_thought.self_consistency_ensemble import (
    SelfConsistencyEnsemble,
)
from pirn_agents.types.messaging.agent_response import AgentResponse
from tests.specializations.conftest import StubLLMProvider


def _make_knot(llm: StubLLMProvider) -> SelfConsistencyEnsemble:
    with Tapestry():
        return SelfConsistencyEnsemble(
            prompt="x",
            llm=llm,
            samples=3,
            _config=KnotConfig(id="sce"),
        )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_majority_vote_answer(self) -> None:
        llm = StubLLMProvider(["Paris", "Paris", "London"])
        with Tapestry() as t:
            SelfConsistencyEnsemble(
                prompt="Capital of France?", llm=llm, samples=3, _config=KnotConfig(id="sce")
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        response = result.outputs["sce"]
        assert isinstance(response, AgentResponse)
        assert response.data == "Paris"

    async def test_makes_n_llm_calls(self) -> None:
        llm = StubLLMProvider(["yes"] * 4)
        with Tapestry() as t:
            SelfConsistencyEnsemble(prompt="q", llm=llm, samples=4, _config=KnotConfig(id="sce"))
        result = await t.run(RunRequest())
        assert result.succeeded
        assert len(llm.calls) == 4

    async def test_single_sample_returns_that_answer(self) -> None:
        llm = StubLLMProvider(["only answer"])
        with Tapestry() as t:
            SelfConsistencyEnsemble(prompt="q", llm=llm, samples=1, _config=KnotConfig(id="sce"))
        result = await t.run(RunRequest())
        assert result.succeeded
        assert result.outputs["sce"].data == "only answer"

    async def test_rejects_non_llm_provider(self) -> None:
        llm = StubLLMProvider(["x"])
        k = _make_knot(llm)
        with self.assertRaisesRegex(TypeError, "LLMProvider"):
            await k.process(
                prompt="q",
                llm=object(),  # pyright: ignore[reportArgumentType]  # bare object() stands in for LLM: constructor must reject
                samples=3,
            )

    async def test_rejects_zero_samples(self) -> None:
        llm = StubLLMProvider(["x"])
        k = _make_knot(llm)
        with self.assertRaisesRegex(ValueError, "samples must be a positive int"):
            await k.process(prompt="q", llm=llm, samples=0)
