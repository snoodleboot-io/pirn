"""``DriftMonitor`` — Knot that detects feature, target, or prediction drift
between a baseline split and a current split.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the baseline and current column values to compute a drift statistic (e.g. PSI or KS per column).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class DriftMonitor(Knot):
    """Detect drift between a baseline split and a current split; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        baseline: Knot,
        current: Knot,
        columns: Knot | Sequence[str],
        threshold: Knot | float = 0.1,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            baseline=baseline,
            current=current,
            columns=columns,
            threshold=threshold,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        baseline: SplitManifest,
        current: SplitManifest,
        columns: Sequence[str] = (),
        threshold: float = 0.1,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            baseline: SplitManifest representing the reference distribution.
            current: SplitManifest representing the live or recent distribution.
            columns: Non-empty sequence of column names to check for drift.
            threshold: Drift score threshold; must be in [0, 1].

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns is empty or threshold is out of range.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("DriftMonitor: columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError("DriftMonitor: every column name must be a non-empty string")
        if not isinstance(threshold, (int, float)):
            raise TypeError("DriftMonitor: threshold must be numeric")
        if threshold < 0.0 or threshold > 1.0:
            raise ValueError("DriftMonitor: threshold must be in [0, 1]")
        raise NotImplementedError(
            "DriftMonitor: real implementation needs the baseline and current column values to "
            "compute a drift statistic (e.g. PSI or KS per column); no synthetic result is produced"
        )
