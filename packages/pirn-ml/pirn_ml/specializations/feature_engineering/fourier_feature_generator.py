"""``FourierFeatureGenerator`` — add sin/cos features for periodic time series.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the time-column values to compute sin/cos terms for each period.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class FourierFeatureGenerator(Knot):
    """Append sin/cos Fourier feature names for periodic columns; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        periods: Knot | Sequence[int],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            columns=columns,
            periods=periods,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        periods: Sequence[int] = (),
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the Fourier feature names.
            columns: Non-empty sequence of column names to generate features for.
            periods: Non-empty sequence of integer periods; each must be >= 2.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns or periods are invalid.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("FourierFeatureGenerator: columns must be non-empty")
        for col in column_tuple:
            if not isinstance(col, str) or not col:
                raise ValueError(
                    "FourierFeatureGenerator: every column name must be a non-empty string"
                )
        period_tuple = tuple(periods)
        if not period_tuple:
            raise ValueError("FourierFeatureGenerator: periods must be non-empty")
        for period in period_tuple:
            if not isinstance(period, int):
                raise TypeError("FourierFeatureGenerator: every period must be an int")
            if period < 2:
                raise ValueError("FourierFeatureGenerator: every period must be >= 2")
        raise NotImplementedError(
            "FourierFeatureGenerator: real implementation needs the time-column values to compute "
            "sin/cos terms for each period; no synthetic result is produced"
        )
