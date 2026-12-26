"""``PredictionDriftMonitor`` — Knot that tracks rolling mean and std of
predictions and alerts when they deviate beyond a configurable sigma
threshold.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the model predictions on the baseline and current windows to compute rolling mean and std.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class PredictionDriftMonitor(Knot):
    """Track rolling prediction statistics and alert on sigma-threshold deviations; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        baseline: Knot,
        current: Knot,
        sigma_threshold: Knot | float = 3.0,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            baseline=baseline,
            current=current,
            sigma_threshold=sigma_threshold,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        baseline: SplitManifest,
        current: SplitManifest,
        sigma_threshold: float = 3.0,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest whose predictions are being monitored.
            baseline: SplitManifest representing the reference prediction distribution.
            current: SplitManifest representing the recent prediction window.
            sigma_threshold: Number of standard deviations for the alert threshold; must be > 0.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If sigma_threshold is not positive.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(sigma_threshold, (int, float)) or sigma_threshold <= 0.0:
            raise ValueError("PredictionDriftMonitor: sigma_threshold must be a positive number")
        raise NotImplementedError(
            "PredictionDriftMonitor: real implementation needs the model predictions on the baseline "
            "and current windows to compute rolling mean and std; no synthetic result is produced"
        )
