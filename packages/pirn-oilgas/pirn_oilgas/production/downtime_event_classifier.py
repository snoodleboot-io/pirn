"""``DowntimeEventClassifier`` — classify well downtime events from production data gaps.

Not implemented yet. This knot will: detect downtime events in a rate series and classify their
cause from supporting evidence. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - SPE-187264-MS, Production Data Analytics for Downtime Classification.
    - API RP 17N — Subsea Production System Reliability and Technical Risk
      Management (downtime categorisation methodology).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class DowntimeEventClassifier(Knot):
    """Classify downtime events detected as gaps in a production rate time series; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        production_series: Knot,
        gap_threshold_hours: Knot | float,
        categories: Knot | tuple[str, ...] = (
            "planned_maintenance",
            "unplanned_shutdown",
            "weather",
            "regulatory",
        ),
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            production_series=production_series,
            gap_threshold_hours=gap_threshold_hours,
            categories=categories,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        production_series: list[dict[str, Any]],
        gap_threshold_hours: float,
        categories: tuple[str, ...] = (
            "planned_maintenance",
            "unplanned_shutdown",
            "weather",
            "regulatory",
        ),
        **_: Any,
    ) -> list[dict[str, Any]]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            production_series: List of dicts with ``timestamp_iso`` and
                ``rate_bopd`` entries in chronological order.
            gap_threshold_hours: Positive float; minimum duration (hours)
                to count as a downtime event.
            categories: Tuple of downtime category labels; first is default.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range or a series entry lacks
                ``timestamp_iso`` or ``rate_bopd``.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(gap_threshold_hours, (int, float)):
            raise TypeError("DowntimeEventClassifier: gap_threshold_hours must be numeric")
        if gap_threshold_hours <= 0:
            raise ValueError("DowntimeEventClassifier: gap_threshold_hours must be positive")
        for entry in production_series:
            if "timestamp_iso" not in entry:
                raise ValueError(
                    "DowntimeEventClassifier: required field 'timestamp_iso' missing from input"
                )
            if "rate_bopd" not in entry:
                raise ValueError(
                    "DowntimeEventClassifier: required field 'rate_bopd' missing from input"
                )
        raise NotImplementedError(
            "DowntimeEventClassifier: not implemented yet (classifying downtime causes needs cause "
            "evidence (alarm, work-order or regulatory records), not only gaps in a rate series); no "
            "synthetic result is produced"
        )
