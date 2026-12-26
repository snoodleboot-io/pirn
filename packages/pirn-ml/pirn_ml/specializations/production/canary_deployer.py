"""``CanaryDeployer`` — SubTapestry that routes a configurable percentage
of traffic to a new model and the rest to the current model, collects
metrics from both, and returns a comparison report.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs live traffic routing and per-arm metric collection for the current and candidate models.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class CanaryDeployer(Knot):
    """Route a configurable traffic share to a new model and compare metrics against the current model; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        current: Knot,
        candidate: Knot,
        split: Knot,
        canary_fraction: Knot | float = 0.1,
        primary_metric: Knot | str = "accuracy",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            current=current,
            candidate=candidate,
            split=split,
            canary_fraction=canary_fraction,
            primary_metric=primary_metric,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        current: ModelManifest,
        candidate: ModelManifest,
        split: SplitManifest,
        canary_fraction: float = 0.1,
        primary_metric: str = "accuracy",
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            current: Current production ModelManifest receiving the majority of traffic.
            candidate: New ModelManifest receiving the canary fraction of traffic.
            split: SplitManifest used to simulate traffic and evaluate both models.
            canary_fraction: Fraction of traffic to route to the candidate; must be in (0, 1).
            primary_metric: Non-empty metric name to compare.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If canary_fraction out of range or primary_metric is empty.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(canary_fraction, (int, float)):
            raise TypeError("CanaryDeployer: canary_fraction must be numeric")
        if canary_fraction <= 0.0 or canary_fraction >= 1.0:
            raise ValueError("CanaryDeployer: canary_fraction must be in (0, 1)")
        if not isinstance(primary_metric, str) or not primary_metric:
            raise ValueError("CanaryDeployer: primary_metric must be a non-empty string")
        raise NotImplementedError(
            "CanaryDeployer: real implementation needs live traffic routing and per-arm metric "
            "collection for the current and candidate models; no synthetic result is produced"
        )
