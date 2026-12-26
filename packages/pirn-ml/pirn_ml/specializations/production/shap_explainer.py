"""``SHAPExplainer`` — Knot that computes SHAP values for a batch of
predictions and returns per-feature importance.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the fitted model and the test rows to compute SHAP values (e.g. the shap package).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class SHAPExplainer(Knot):
    """Compute SHAP values for a batch of predictions and return per-feature importance; not implemented, raises ``NotImplementedError``."""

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
            model: ModelManifest reference to explain.
            split: SplitManifest whose test partition is used as the explanation batch.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            NotImplementedError: Always, once inputs validate.
        """

        raise NotImplementedError(
            "SHAPExplainer: real implementation needs the fitted model and the test rows to compute "
            "SHAP values (e.g. the shap package); no synthetic result is produced"
        )
