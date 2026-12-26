"""``Encoder`` — categorical encoder over a :class:`SplitManifest`.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will fit the encoding (one-hot,
ordinal, or target mean) on the train partition's rows and apply it to every
partition. Renaming the partition manifests would claim an encoding that was
never applied, so no synthetic result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``columns`` (sequence of str), and ``method`` (str) via process().
    2. Validate columns is non-empty and all elements are non-empty strings.
    3. Validate method is one of the valid encoding methods.
    4. Raise ``NotImplementedError``.

Math:
    onehot:  for column c with categories {v_1, ..., v_k},
             produce k binary columns: indicator(x == v_j) for j in 1..k
    ordinal: map each category to its rank index in sorted order
    target:  x_encoded = mean(y | x == v_j) estimated on the train split

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class Encoder(Knot):
    """Categorical encoder (onehot / ordinal / target); not implemented, raises."""

    valid_methods: ClassVar[frozenset[str]] = frozenset({"onehot", "ordinal", "target"})

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        method: Knot | str = "onehot",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(split=split, columns=columns, method=method, _config=_config, **kwargs)

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        method: str = "onehot",
        **_: Any,
    ) -> SplitManifest:
        """Encode the configured columns; validates, then raises.

        Args:
            split: SplitManifest whose partitions are logically tagged with the encoding suffix.
            columns: Non-empty sequence of column names to encode.
            method: Encoding method; must be one of ``valid_methods``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns is empty, any element is empty, or method is invalid.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("Encoder: columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError("Encoder: every column name must be a non-empty string")
        if method not in self.valid_methods:
            raise ValueError(f"Encoder: method must be one of {sorted(self.valid_methods)}")
        raise NotImplementedError(
            "Encoder: real encoding must be fitted on the train rows and applied to every partition "
            "(e.g. scikit-learn OneHotEncoder / OrdinalEncoder / TargetEncoder); a manifest holds no rows, so no "
            "synthetic result is produced"
        )
