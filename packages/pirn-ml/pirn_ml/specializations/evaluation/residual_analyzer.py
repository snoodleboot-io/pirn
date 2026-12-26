"""``ResidualAnalyzer`` — Knot that computes regression residuals, a
histogram, Q-Q plot data, Durbin-Watson statistic, and a
heteroscedasticity flag.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs model predictions and targets on the test rows to compute residual statistics (e.g. scipy, statsmodels).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class ResidualAnalyzer(Knot):
    """Compute regression residual diagnostics including Durbin-Watson and heteroscedasticity flag; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        n_bins: Knot | int = 20,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            n_bins=n_bins,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        n_bins: int = 20,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference for a regression task.
            split: SplitManifest whose test partition is used for residual computation.
            n_bins: Number of histogram bins; must be an int >= 2.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If n_bins is not an int >= 2.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(n_bins, int) or n_bins < 2:
            raise ValueError("ResidualAnalyzer: n_bins must be an int >= 2")
        raise NotImplementedError(
            "ResidualAnalyzer: real implementation needs model predictions and targets on the test "
            "rows to compute residual statistics (e.g. scipy, statsmodels); no synthetic result is "
            "produced"
        )
