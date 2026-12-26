"""``CalibrationFitter`` — Knot that fits a Platt scaling or isotonic
regression calibrator on held-out probabilities and returns the calibrated
model reference.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs a Platt / isotonic calibrator fitted on held-out predicted probabilities (e.g. scikit-learn CalibratedClassifierCV).
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class CalibrationFitter(Knot):
    """Fit a calibration wrapper on a model using held-out probability estimates; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        method: Knot | str = "platt",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            method=method,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        method: str = "platt",
        **_: Any,
    ) -> ModelManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest whose raw probability outputs will be calibrated.
            split: SplitManifest whose test partition is used as the calibration hold-out set.
            method: Calibration method; must be one of {"platt", "isotonic"}.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If method is not a valid calibration method.
            NotImplementedError: Always, once inputs validate.
        """
        allowed = {"platt", "isotonic"}
        if method not in allowed:
            raise ValueError(f"CalibrationFitter: method must be one of {allowed}, got {method!r}")
        raise NotImplementedError(
            "CalibrationFitter: real implementation needs a Platt / isotonic calibrator fitted on "
            "held-out predicted probabilities (e.g. scikit-learn CalibratedClassifierCV); no "
            "synthetic result is produced"
        )
