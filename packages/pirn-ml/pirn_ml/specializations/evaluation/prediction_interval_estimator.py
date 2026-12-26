"""``PredictionIntervalEstimator`` — Knot that fits a conformal prediction
wrapper to produce calibrated prediction intervals alongside point predictions.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs a conformal predictor calibrated on held-out residuals (e.g. MAPIE).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class PredictionIntervalEstimator(Knot):
    """Wrap a model with conformal prediction to produce calibrated intervals; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        coverage: Knot | float = 0.9,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            coverage=coverage,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        coverage: float = 0.9,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest to wrap with conformal prediction.
            split: SplitManifest whose test partition is used for interval calibration.
            coverage: Target coverage probability; must be a float in (0, 1).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If coverage is not numeric.
            ValueError: If coverage is not in (0, 1).
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(coverage, (int, float)):
            raise TypeError("PredictionIntervalEstimator: coverage must be numeric")
        cov = float(coverage)
        if cov <= 0.0 or cov >= 1.0:
            raise ValueError("PredictionIntervalEstimator: coverage must be in (0, 1)")
        raise NotImplementedError(
            "PredictionIntervalEstimator: real implementation needs a conformal predictor calibrated "
            "on held-out residuals (e.g. MAPIE); no synthetic result is produced"
        )
