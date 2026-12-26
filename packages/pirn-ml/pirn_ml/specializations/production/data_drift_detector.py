"""``DataDriftDetector`` — Knot that compares input feature distributions
(PSI, KS test) between reference and current windows and flags drifted features.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the reference and current feature rows to compute PSI and KS statistics (e.g. scipy.stats.ks_2samp).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class DataDriftDetector(Knot):
    """Detect PSI and KS-based feature distribution drift between reference and current windows; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        reference: Knot,
        current: Knot,
        features: Knot | Sequence[str],
        psi_threshold: Knot | float = 0.2,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            reference=reference,
            current=current,
            features=features,
            psi_threshold=psi_threshold,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        reference: SplitManifest,
        current: SplitManifest,
        features: Sequence[str] = (),
        psi_threshold: float = 0.2,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            reference: SplitManifest representing the baseline feature distribution.
            current: SplitManifest representing the live or recent feature distribution.
            features: Non-empty sequence of feature names to check.
            psi_threshold: PSI threshold for drift detection; must be >= 0.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If features is empty or psi_threshold < 0.
            NotImplementedError: Always, once inputs validate.
        """
        feature_tuple = tuple(features)
        if not feature_tuple:
            raise ValueError("DataDriftDetector: features must be non-empty")
        for feat in feature_tuple:
            if not isinstance(feat, str) or not feat:
                raise ValueError("DataDriftDetector: every feature name must be a non-empty string")
        if not isinstance(psi_threshold, (int, float)) or psi_threshold < 0.0:
            raise ValueError("DataDriftDetector: psi_threshold must be a non-negative number")
        raise NotImplementedError(
            "DataDriftDetector: real implementation needs the reference and current feature rows to "
            "compute PSI and KS statistics (e.g. scipy.stats.ks_2samp); no synthetic result is "
            "produced"
        )
