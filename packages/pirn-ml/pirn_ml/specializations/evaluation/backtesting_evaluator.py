"""``BacktestingEvaluator`` — Knot that evaluates a forecasting model on
rolling historical windows, returning per-window and aggregate metrics.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the fitted forecasting model re-scored on rolling historical windows of the test rows.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class BacktestingEvaluator(Knot):
    """Evaluate a forecasting model on rolling historical windows; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        n_windows: Knot | int = 5,
        metric: Knot | str = "mape",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            n_windows=n_windows,
            metric=metric,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        n_windows: int = 5,
        metric: str = "mape",
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference for a forecasting task.
            split: SplitManifest used as the historical data pool for rolling windows.
            n_windows: Number of rolling windows; must be an int >= 1.
            metric: Metric name to report; must be a non-empty string.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If n_windows < 1 or metric is empty.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(n_windows, int) or n_windows < 1:
            raise ValueError("BacktestingEvaluator: n_windows must be an int >= 1")
        if not isinstance(metric, str) or not metric:
            raise ValueError("BacktestingEvaluator: metric must be a non-empty string")
        raise NotImplementedError(
            "BacktestingEvaluator: real implementation needs the fitted forecasting model re-scored "
            "on rolling historical windows of the test rows; no synthetic result is produced"
        )
