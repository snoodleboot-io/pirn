"""``ConceptDriftDetector`` — Knot that monitors model prediction
distribution over time via ADWIN or Page-Hinkley test and signals
drift when detected.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the prediction stream replayed through an ADWIN / Page-Hinkley detector (e.g. river).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class ConceptDriftDetector(Knot):
    """Monitor prediction distribution drift via ADWIN or Page-Hinkley test; not implemented, raises ``NotImplementedError``."""

    valid_methods: ClassVar[frozenset[str]] = frozenset({"adwin", "page_hinkley"})

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        method: Knot | str = "adwin",
        delta: Knot | float = 0.002,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            method=method,
            delta=delta,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        method: str = "adwin",
        delta: float = 0.002,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest whose prediction distribution is being monitored.
            split: SplitManifest representing the current prediction window.
            method: Drift detection method; must be one of {"adwin", "page_hinkley"}.
            delta: Sensitivity parameter; must be a positive number.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If method is invalid or delta is not positive.
            NotImplementedError: Always, once inputs validate.
        """
        if method not in self.valid_methods:
            raise ValueError(
                f"ConceptDriftDetector: method must be one of {sorted(self.valid_methods)}, got {method!r}"
            )
        if not isinstance(delta, (int, float)) or delta <= 0.0:
            raise ValueError("ConceptDriftDetector: delta must be a positive number")
        raise NotImplementedError(
            "ConceptDriftDetector: real implementation needs the prediction stream replayed through "
            "an ADWIN / Page-Hinkley detector (e.g. river); no synthetic result is produced"
        )
