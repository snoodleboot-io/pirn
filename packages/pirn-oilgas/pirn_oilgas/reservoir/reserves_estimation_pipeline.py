"""``ReservesEstimationPipeline`` — estimate proved, probable, and possible reserves using decline curve analysis.

Not implemented yet. This knot will: estimate proved, probable and possible reserves and EUR
from production history. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - SPE-PRMS-2018 — Petroleum Resources Management System, Section 2
      (reserves categories and uncertainty).
    - Arps, J.J. (1945). Analysis of decline curves. *Trans. AIME*, 160,
      228-247. SPE-945228-G.
    - Ahmed, T. (2010). *Reservoir Engineering Handbook*, 4th ed. Gulf
      Professional Publishing, Chapter 11 (reserves estimation).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class ReservesEstimationPipeline(Knot):
    """Estimate 1P/2P/3P reserves and EUR from a production history using decline analysis; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        production_history: Knot,
        economic_limit_bopd: Knot | float,
        royalty_rate: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            production_history=production_history,
            economic_limit_bopd=economic_limit_bopd,
            royalty_rate=royalty_rate,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        production_history: list[dict[str, Any]],
        economic_limit_bopd: float,
        royalty_rate: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            production_history: List of dicts with ``date_iso`` and ``rate_bopd``
                in chronological order.
            economic_limit_bopd: Positive economic rate limit in BOPD.
            royalty_rate: Royalty fraction in [0, 1).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(economic_limit_bopd, (int, float)):
            raise TypeError("ReservesEstimationPipeline: economic_limit_bopd must be numeric")
        if economic_limit_bopd <= 0:
            raise ValueError("ReservesEstimationPipeline: economic_limit_bopd must be positive")
        if not isinstance(royalty_rate, (int, float)):
            raise TypeError("ReservesEstimationPipeline: royalty_rate must be numeric")
        if not (0.0 <= royalty_rate < 1.0):
            raise ValueError("ReservesEstimationPipeline: royalty_rate must be in [0, 1)")
        raise NotImplementedError(
            "ReservesEstimationPipeline: not implemented yet (SEC/PRMS reserves categories need a "
            "decline-curve fit with uncertainty, not fixed probable/possible fractions of proved "
            "reserves); no synthetic result is produced"
        )
