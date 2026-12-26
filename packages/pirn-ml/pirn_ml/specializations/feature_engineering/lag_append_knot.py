"""``LagAppendKnot`` — internal core knot used by
:class:`LagFeatureGenerator` to append lag-feature names to every
partition of a :class:`SplitManifest`.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the time-ordered row values shifted by each lag to compute the lag columns.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class LagAppendKnot(Knot):
    """Append ``<column>_lag_<N>`` feature names to every partition; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        time_column: Knot | str,
        columns: Knot | Sequence[str],
        lags: Knot | Sequence[int],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            time_column=time_column,
            columns=columns,
            lags=lags,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        time_column: str = "",
        columns: Sequence[str] = (),
        lags: Sequence[int] = (),
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the new lag feature names.
            time_column: Non-empty name of the time column (passed through for provenance).
            columns: Non-empty sequence of column names to lag.
            lags: Non-empty sequence of lag integers.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If time_column, columns, or lags are invalid.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(time_column, str) or not time_column:
            raise ValueError("LagAppendKnot: time_column must be a non-empty string")
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("LagAppendKnot: columns must be non-empty")
        lag_tuple = tuple(lags)
        if not lag_tuple:
            raise ValueError("LagAppendKnot: lags must be non-empty")
        raise NotImplementedError(
            "LagAppendKnot: real implementation needs the time-ordered row values shifted by each lag "
            "to compute the lag columns; no synthetic result is produced"
        )
