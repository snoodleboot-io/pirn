"""``ThresholdOptimizer`` — Knot that sweeps classification thresholds
(0.01-0.99) and finds the optimal threshold maximising the requested metric.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs predicted probabilities and binary labels on the test rows to sweep thresholds against the metric.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class ThresholdOptimizer(Knot):
    """Sweep classification thresholds 0.01-0.99 and find the optimal operating point; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        metric: Knot | str = "f1",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            metric=metric,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        metric: str = "f1",
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference whose class probabilities are being thresholded.
            split: SplitManifest whose test partition drives the threshold sweep.
            metric: Optimization metric; must be one of {"f1", "precision", "recall"}.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If metric is not in the allowed set.
            NotImplementedError: Always, once inputs validate.
        """
        allowed = {"f1", "precision", "recall"}
        if metric not in allowed:
            raise ValueError(f"ThresholdOptimizer: metric must be one of {allowed}, got {metric!r}")
        raise NotImplementedError(
            "ThresholdOptimizer: real implementation needs predicted probabilities and binary labels "
            "on the test rows to sweep thresholds against the metric; no synthetic result is produced"
        )
