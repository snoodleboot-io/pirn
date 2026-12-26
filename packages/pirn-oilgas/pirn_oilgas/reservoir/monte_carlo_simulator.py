"""``MonteCarloSimulator`` — Monte-Carlo OOIP / reserves uncertainty simulation.

Not implemented yet. This knot will: run a Monte-Carlo simulation over input parameter
distributions to produce P10/P50/P90 estimates. ``process()`` validates its inputs and then
raises ``NotImplementedError``; no synthetic result is produced.

References:
    - SPE-PRMS-2018, Petroleum Resources Management System (Section 4.3 —
      probabilistic resource estimation).
    - Hammersley, J.M. & Handscomb, D.C. (1964). *Monte Carlo Methods*.
      Methuen & Co., Chapter 1.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class MonteCarloSimulator(Knot):
    """Run a Monte-Carlo simulation over a configured number of trials; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        deterministic_estimate: Knot,
        trial_count: Knot | int,
        seed: Knot | int = 0,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            deterministic_estimate=deterministic_estimate,
            trial_count=trial_count,
            seed=seed,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        deterministic_estimate: float,
        trial_count: int,
        seed: int = 0,
        **_: Any,
    ) -> dict[str, float]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            deterministic_estimate: Central deterministic value around which
                uncertainty is sampled.
            trial_count: Positive integer number of Monte-Carlo trials.
            seed: Integer random seed for reproducibility (default 0).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(trial_count, int) or trial_count <= 0:
            raise ValueError("MonteCarloSimulator: trial_count must be a positive integer")
        if not isinstance(seed, int):
            raise TypeError("MonteCarloSimulator: seed must be an integer")
        raise NotImplementedError(
            "MonteCarloSimulator: not implemented yet (sampling needs per-parameter input "
            "distributions (e.g. area, thickness, porosity), not a single point estimate with an "
            "assumed spread); no synthetic result is produced"
        )
