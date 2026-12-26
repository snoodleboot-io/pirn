"""``LIMEExplainer`` — Knot that generates LIME explanations for
individual predictions and returns per-feature importance for each
explained instance.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the fitted model and the test rows to fit local surrogate models (e.g. the lime package).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class LIMEExplainer(Knot):
    """Generate LIME explanations for individual predictions; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        n_samples: Knot | int = 100,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            n_samples=n_samples,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        n_samples: int = 100,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to explain.
            split: SplitManifest whose test partition contains instances to explain.
            n_samples: Number of perturbation samples; must be an int >= 1.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If n_samples < 1.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(n_samples, int) or n_samples < 1:
            raise ValueError("LIMEExplainer: n_samples must be an int >= 1")

        raise NotImplementedError(
            "LIMEExplainer: real implementation needs the fitted model and the test rows to fit local "
            "surrogate models (e.g. the lime package); no synthetic result is produced"
        )
