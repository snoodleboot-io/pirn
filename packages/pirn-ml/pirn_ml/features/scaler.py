"""``Scaler`` — fit a scaler on the train split and transform every partition.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will fit the scaling statistics on the
train partition's rows and apply them to every partition. Renaming the
partition manifests would claim a scaling that was never applied, so no
synthetic result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``columns`` (sequence of str), and ``method`` (str) via process().
    2. Validate columns is non-empty and method is valid.
    3. Raise ``NotImplementedError``.

Math:
    standardise (z-score): x_scaled = (x - mu) / sigma, mu and sigma from x_train
    minmax:   x_scaled = (x - x_min) / (x_max - x_min), from x_train
    robust:   x_scaled = (x - median(x_train)) / IQR(x_train)

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class Scaler(Knot):
    """Feature scaler (standardise / minmax / robust); not implemented, raises."""

    valid_methods: ClassVar[frozenset[str]] = frozenset({"standardise", "minmax", "robust"})

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        method: Knot | str = "standardise",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(split=split, columns=columns, method=method, _config=_config, **kwargs)

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        method: str = "standardise",
        **_: Any,
    ) -> SplitManifest:
        """Scale the configured columns; validates, then raises.

        Args:
            split: SplitManifest whose partitions are logically tagged with the scaling suffix.
            columns: Non-empty sequence of column names to scale.
            method: Scaling method; must be one of ``valid_methods``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns is empty or method is invalid.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("Scaler: columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError("Scaler: every column name must be a non-empty string")
        if method not in self.valid_methods:
            raise ValueError(f"Scaler: method must be one of {sorted(self.valid_methods)}")
        raise NotImplementedError(
            "Scaler: real scaling must fit statistics on the train rows and transform every partition "
            "(e.g. scikit-learn StandardScaler / MinMaxScaler / RobustScaler); a manifest holds no rows, so no "
            "synthetic result is produced"
        )
