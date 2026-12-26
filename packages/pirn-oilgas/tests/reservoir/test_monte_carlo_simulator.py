"""Unit tests for :class:`MonteCarloSimulator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.reservoir.monte_carlo_simulator import MonteCarloSimulator


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self, trial_count: int = 1000) -> MonteCarloSimulator:
        return MonteCarloSimulator(
            deterministic_estimate=None,  # pyright: ignore[reportArgumentType]  # None on purpose: exercises the deterministic_estimate missing-input check
            trial_count=trial_count,
            _config=KnotConfig(id="mc", validate_io=False),
        )

    async def test_rejects_non_positive_trial_count(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "trial_count"):
            await knot.process(deterministic_estimate=100.0, trial_count=0)

    async def test_rejects_non_int_seed(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "seed"):
            await knot.process(deterministic_estimate=100.0, trial_count=10, seed="x")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the seed type guard

    async def test_raises_not_implemented(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "MonteCarloSimulator"):
            await knot.process(deterministic_estimate=100.0, trial_count=1000, seed=42)
