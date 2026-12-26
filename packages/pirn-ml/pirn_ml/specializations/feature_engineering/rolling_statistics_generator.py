"""``RollingStatisticsGenerator`` — compute rolling statistics for time
series features over configurable windows.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the time-ordered row values aggregated over each rolling window to compute the statistics.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class RollingStatisticsGenerator(Knot):
    """Append rolling statistic feature names to a time-series SplitManifest; not implemented, raises ``NotImplementedError``."""

    valid_statistics: ClassVar[frozenset[str]] = frozenset({"mean", "std", "min", "max"})

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        windows: Knot | Sequence[int] = (7, 14),
        statistics: Knot | Sequence[str] = ("mean", "std"),
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            columns=columns,
            windows=windows,
            statistics=statistics,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        windows: Sequence[int] = (7, 14),
        statistics: Sequence[str] = ("mean", "std"),
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the rolling feature names.
            columns: Non-empty sequence of column names.
            windows: Non-empty sequence of window sizes; each must be an int >= 1.
            statistics: Non-empty sequence of statistic names from the valid set.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any input fails validation.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("RollingStatisticsGenerator: columns must be non-empty")
        for col in column_tuple:
            if not isinstance(col, str) or not col:
                raise ValueError(
                    "RollingStatisticsGenerator: every column name must be a non-empty string"
                )
        window_tuple = tuple(windows)
        if not window_tuple:
            raise ValueError("RollingStatisticsGenerator: windows must be non-empty")
        for w in window_tuple:
            if not isinstance(w, int):
                raise TypeError("RollingStatisticsGenerator: every window must be an int")
            if w < 1:
                raise ValueError("RollingStatisticsGenerator: every window must be >= 1")
        stat_tuple = tuple(statistics)
        if not stat_tuple:
            raise ValueError("RollingStatisticsGenerator: statistics must be non-empty")
        for stat in stat_tuple:
            if stat not in self.valid_statistics:
                raise ValueError(
                    f"RollingStatisticsGenerator: statistic {stat!r} must be "
                    f"one of {sorted(self.valid_statistics)}"
                )
        raise NotImplementedError(
            "RollingStatisticsGenerator: real implementation needs the time-ordered row values "
            "aggregated over each rolling window to compute the statistics; no synthetic result is "
            "produced"
        )
