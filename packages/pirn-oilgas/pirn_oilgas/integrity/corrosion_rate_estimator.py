"""``CorrosionRateEstimator`` — estimate corrosion rates between pig runs.

Not implemented yet. This knot will: match anomaly features between two pig runs and divide per-
feature wall loss by the elapsed years. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - ASME B31G-2012, Manual for Determining the Remaining Strength of Corroded
      Pipelines.
    - NACE SP0502-2010, Pipeline External Corrosion Direct Assessment
      Methodology.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class CorrosionRateEstimator(Knot):
    """Estimate per-feature corrosion rates between two pig runs; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        previous_run: Knot,
        current_run: Knot,
        years_between: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            previous_run=previous_run,
            current_run=current_run,
            years_between=years_between,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        previous_run: dict[str, Any],
        current_run: dict[str, Any],
        years_between: float,
        **_: Any,
    ) -> dict[str, float]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            previous_run: Pig-run feature dict from the earlier inspection.
            current_run: Pig-run feature dict from the more recent inspection.
            years_between: Positive elapsed time in years between the two runs.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(years_between, (int, float)):
            raise TypeError("CorrosionRateEstimator: years_between must be numeric")
        if years_between <= 0.0:
            raise ValueError("CorrosionRateEstimator: years_between must be positive")
        if "feature_count" not in current_run:
            raise ValueError(
                "CorrosionRateEstimator: required field 'feature_count' missing from input"
            )
        raise NotImplementedError(
            "CorrosionRateEstimator: not implemented yet (per-feature metal-loss rates require "
            "matching anomaly features between the two pig runs and dividing the wall loss by the "
            "elapsed years, but the run records carry only a feature count); no synthetic result is "
            "produced"
        )
