"""``FrequencyEncoder`` — replace each category with its frequency in the
training set.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs category frequencies counted on the train rows and mapped onto every partition.
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class FrequencyEncoder(Knot):
    """Replace a categorical column with per-category training frequencies; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        categorical_column: Knot | str,
        default_frequency: Knot | float = 0.0,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            categorical_column=categorical_column,
            default_frequency=default_frequency,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        categorical_column: str = "",
        default_frequency: float = 0.0,
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the frequency-encoded suffix.
            categorical_column: Non-empty name of the categorical column.
            default_frequency: Frequency value for unseen categories; must be >= 0.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If categorical_column is empty or default_frequency is negative.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(categorical_column, str) or not categorical_column:
            raise ValueError("FrequencyEncoder: categorical_column must be a non-empty string")
        if not isinstance(default_frequency, (int, float)):
            raise TypeError("FrequencyEncoder: default_frequency must be a number")
        df = float(default_frequency)
        if df < 0.0:
            raise ValueError("FrequencyEncoder: default_frequency must be >= 0.0")
        raise NotImplementedError(
            "FrequencyEncoder: real implementation needs category frequencies counted on the train "
            "rows and mapped onto every partition; no synthetic result is produced"
        )
