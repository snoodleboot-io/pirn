"""``FairnessAudit`` — per-group metric audit (demographic parity / equal
opportunity).

Not implemented yet. ``process()`` validates ``sensitive_columns`` and then
raises ``NotImplementedError``. The real knot will compute per-group
selection rates and error rates on the test partition from model
predictions. No synthetic parity scores are produced.

Algorithm:
    1. Receive ``model`` (ModelManifest), ``split`` (SplitManifest), and
       ``sensitive_columns`` (sequence of str) via process().
    2. Validate that sensitive_columns is non-empty and all elements are non-empty strings.
    3. Raise ``NotImplementedError``.

References:
    - Hardt, Price & Srebro (2016) Equality of Opportunity in Supervised Learning.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.eval_report_payload import EvalReportPayload
from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class FairnessAudit(Knot):
    """Per-group metric audit on the test partition."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        sensitive_columns: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            sensitive_columns=sensitive_columns,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        sensitive_columns: Sequence[str] = (),
        **_: Any,
    ) -> EvalReportPayload:
        """Compute per-group parity scores for each sensitive column and return an EvalReportPayload.

        Args:
            model: ModelManifest reference to audit.
            split: SplitManifest whose test partition is used for per-group scoring.
            sensitive_columns: Non-empty sequence of sensitive column name strings.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If sensitive_columns is empty or any element is not a non-empty string.
            NotImplementedError: Always, once inputs validate; real per-group audits need
                model predictions and group labels (e.g. fairlearn).
        """
        column_tuple = tuple(sensitive_columns)
        if not column_tuple:
            raise ValueError("FairnessAudit: sensitive_columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError(
                    "FairnessAudit: every sensitive column name must be a non-empty string"
                )
        raise NotImplementedError(
            "FairnessAudit: real per-group parity needs model predictions and group labels "
            "(e.g. fairlearn MetricFrame); no synthetic result is produced"
        )
