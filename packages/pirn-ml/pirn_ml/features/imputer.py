"""``Imputer`` — missing-value imputation over a :class:`SplitManifest`.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will fit the fill value (mean, median
or constant) on the train partition's rows and apply it to every partition.
Renaming the partition manifests would claim an imputation that never
happened, so no synthetic result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``columns`` (sequence of str), ``method`` (str),
       and ``constant_value`` (Any) via process().
    2. Validate columns is non-empty, method is valid, and constant_value is set when
       method is ``"constant"``.
    3. Raise ``NotImplementedError``.

Math:
    mean imputation:    x_fill = (1/n) * sum(x_i for non-missing x_i)
    median imputation:  x_fill = middle value of sorted non-missing x_i
    constant:           x_fill = constant_value (user-supplied scalar)

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class Imputer(Knot):
    """Missing-value imputer (mean / median / constant); not implemented, raises."""

    valid_methods: ClassVar[frozenset[str]] = frozenset({"mean", "median", "constant"})

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        method: Knot | str = "median",
        constant_value: Knot | Any = None,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            columns=columns,
            method=method,
            constant_value=constant_value,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        method: str = "median",
        constant_value: Any = None,
        **_: Any,
    ) -> SplitManifest:
        """Impute the configured columns; validates, then raises.

        Args:
            split: SplitManifest whose partitions are logically tagged with the imputation suffix.
            columns: Non-empty sequence of column names to impute.
            method: Imputation method; must be one of ``valid_methods``.
            constant_value: Required when method is ``"constant"``; the fill value.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns is empty, method is invalid, or constant method has no value.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("Imputer: columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError("Imputer: every column name must be a non-empty string")
        if method not in self.valid_methods:
            raise ValueError(f"Imputer: method must be one of {sorted(self.valid_methods)}")
        if method == "constant" and constant_value is None:
            raise ValueError("Imputer: constant method requires constant_value")
        raise NotImplementedError(
            "Imputer: real imputation must fit the fill value on the train rows and apply it to every "
            "partition (e.g. scikit-learn SimpleImputer); a manifest holds no rows, so no synthetic result "
            "is produced"
        )
