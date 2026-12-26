"""Unit tests for :class:`OutcomeSimulator`."""

from __future__ import annotations

import unittest

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.specializations.reflection.outcome_simulator import (
    OutcomeSimulator,
)
from pirn_agents.specializations.reflection.simulation_result import (
    SimulationResult,
)
from tests.specializations.conftest import StubLLMProvider

_SIMULATION_RESPONSE = (
    "Best case:\nEverything works perfectly.\n"
    "Neutral case:\nPartial success with minor issues.\n"
    "Worst case:\nComplete failure and rollback required."
)


class TestOutcomeSimulatorProcess(unittest.IsolatedAsyncioTestCase):
    async def test_returns_simulation_result_with_three_cases(self) -> None:
        llm = StubLLMProvider([_SIMULATION_RESPONSE])
        with Tapestry() as t:
            OutcomeSimulator(
                action="Deploy new service to production.",
                llm=llm,
                _config=KnotConfig(id="sim"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        sim = result.outputs["sim"]
        assert isinstance(sim, SimulationResult)
        assert "perfectly" in sim.metadata.best_case
        assert "minor" in sim.metadata.neutral_case
        assert "failure" in sim.data

    async def test_missing_section_yields_empty_string(self) -> None:
        llm = StubLLMProvider(["Best case:\nGood outcome."])
        with Tapestry() as t:
            OutcomeSimulator(
                action="Do something.",
                llm=llm,
                _config=KnotConfig(id="sim"),
            )
        result = await t.run(RunRequest())
        sim = result.outputs["sim"]
        assert sim.metadata.neutral_case == ""
        assert sim.data == ""
        assert "Good outcome" in sim.metadata.best_case

    async def test_makes_one_llm_call(self) -> None:
        llm = StubLLMProvider([_SIMULATION_RESPONSE])
        with Tapestry() as t:
            OutcomeSimulator(
                action="action",
                llm=llm,
                _config=KnotConfig(id="sim"),
            )
        await t.run(RunRequest())
        assert len(llm.calls) == 1

    async def test_rejects_non_llm_provider(self) -> None:
        with self.assertRaises(TypeError):
            with Tapestry():
                OutcomeSimulator(
                    action="action",
                    llm=0,  # pyright: ignore[reportArgumentType]  # int instead of LLM provider: constructor must reject it
                    _config=KnotConfig(id="sim"),
                )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_process_rejects_non_llm_provider(self) -> None:
        with Tapestry():
            k = OutcomeSimulator(
                action="do something",
                llm=StubLLMProvider(["Best case:\nGood."]),
                _config=KnotConfig(id="x"),
            )
        result = await k({"action": "do something", "llm": "not-a-provider"})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_process_rejects_non_string_action(self) -> None:
        llm = StubLLMProvider(["Best case:\nGood."])
        with Tapestry():
            k = OutcomeSimulator(action="do something", llm=llm, _config=KnotConfig(id="x"))
        result = await k({"action": 42, "llm": llm})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"
