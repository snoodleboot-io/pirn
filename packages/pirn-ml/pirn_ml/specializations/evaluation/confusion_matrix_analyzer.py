"""``ConfusionMatrixAnalyzer`` — Knot that computes the confusion matrix
and per-class precision, recall, and F1 with macro/weighted averages.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs model predictions on the test rows to tabulate the confusion matrix (e.g. scikit-learn confusion_matrix).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class ConfusionMatrixAnalyzer(Knot):
    """Compute confusion matrix and per-class classification metrics; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        class_labels: Knot | Sequence[str] | None = None,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            class_labels=class_labels,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        class_labels: Sequence[str] | None = None,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to evaluate.
            split: SplitManifest whose test partition is used for predictions.
            class_labels: Optional sequence of class label strings; defaults to ("class_0", "class_1").

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            NotImplementedError: Always, once inputs validate.
        """
        raise NotImplementedError(
            "ConfusionMatrixAnalyzer: real implementation needs model predictions on the test rows to "
            "tabulate the confusion matrix (e.g. scikit-learn confusion_matrix); no synthetic result "
            "is produced"
        )
