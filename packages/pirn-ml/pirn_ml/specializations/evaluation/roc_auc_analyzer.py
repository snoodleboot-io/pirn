"""``ROCAUCAnalyzer`` — Knot that computes the ROC curve, AUC, and
optimal operating point for a binary classifier.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs predicted probabilities and binary labels on the test rows (e.g. scikit-learn roc_curve).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class ROCAUCAnalyzer(Knot):
    """Compute ROC curve, AUC, and optimal operating point; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(model=model, split=split, _config=_config, **kwargs)

    async def process(
        self, model: ModelManifest, split: SplitManifest, **_: Any
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to evaluate.
            split: SplitManifest whose test partition is used for ROC computation.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            NotImplementedError: Always, once inputs validate.
        """
        raise NotImplementedError(
            "ROCAUCAnalyzer: real implementation needs predicted probabilities and binary labels on "
            "the test rows (e.g. scikit-learn roc_curve); no synthetic result is produced"
        )
