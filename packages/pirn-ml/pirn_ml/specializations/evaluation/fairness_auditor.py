"""``FairnessAuditor`` — Knot that computes demographic parity, equalized
odds, and individual fairness metrics across protected attribute groups.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs model predictions and protected-attribute values on the test rows (e.g. fairlearn MetricFrame).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class FairnessAuditor(Knot):
    """Compute demographic parity, equalized odds, and individual fairness metrics; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        protected_attributes: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            protected_attributes=protected_attributes,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        protected_attributes: Sequence[str] = (),
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to audit for fairness.
            split: SplitManifest whose test partition contains protected attribute labels.
            protected_attributes: Non-empty sequence of protected attribute column names.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If protected_attributes is empty or contains invalid names.
            NotImplementedError: Always, once inputs validate.
        """
        attrs = tuple(protected_attributes)
        if not attrs:
            raise ValueError("FairnessAuditor: protected_attributes must be non-empty")
        for attr in attrs:
            if not isinstance(attr, str) or not attr:
                raise ValueError(
                    "FairnessAuditor: every protected attribute must be a non-empty string"
                )
        raise NotImplementedError(
            "FairnessAuditor: real implementation needs model predictions and protected-attribute "
            "values on the test rows (e.g. fairlearn MetricFrame); no synthetic result is produced"
        )
