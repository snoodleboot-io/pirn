"""``Explainer`` — SHAP / permutation feature importance over a model + split.

Not implemented yet. ``process()`` validates ``method`` and then raises
``NotImplementedError``. The real knot will fit-free-score the model on the
test partition (permutation importance, SHAP values or linear coefficients).
No synthetic importances are produced.

Algorithm:
    1. Receive ``model`` (ModelManifest), ``split`` (SplitManifest), and ``method`` (str) via process().
    2. Validate method against valid_methods.
    3. Raise ``NotImplementedError``.

References:
    - Lundberg & Lee (2017) A Unified Approach to Interpreting Model Predictions.
    - Breiman (2001) Random Forests (permutation importance).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class Explainer(Knot):
    """Per-feature importance estimator over a (model, split) pair."""

    valid_methods: ClassVar[frozenset[str]] = frozenset({"permutation", "shap", "linear"})

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        method: Knot | str = "permutation",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(model=model, split=split, method=method, _config=_config, **kwargs)

    async def process(
        self, model: ModelManifest, split: SplitManifest, method: str = "permutation", **_: Any
    ) -> Mapping[str, float]:
        """Compute feature importances for each model feature using the configured method and return a feature-to-importance mapping.

        Args:
            model: ModelManifest reference whose feature list drives the explanation.
            split: SplitManifest whose test partition is used for importance scoring.
            method: Importance method; must be one of ``valid_methods``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If method is not in valid_methods.
            NotImplementedError: Always, once inputs validate; real importances need
                a fitted model plus ``shap`` or scikit-learn permutation importance.
        """
        if method not in self.valid_methods:
            raise ValueError(f"Explainer: method must be one of {sorted(self.valid_methods)}")
        raise NotImplementedError(
            "Explainer: real importances need a fitted model scored with shap or scikit-learn "
            "permutation importance; no synthetic result is produced"
        )
