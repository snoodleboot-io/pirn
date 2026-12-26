"""``PolynomialFeatures`` — polynomial / interaction feature expansion.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will compute the polynomial and
interaction terms from the row values. Appending the feature names to the
manifests would claim columns that were never computed, so no synthetic
result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``columns`` (sequence of str), and ``degree`` (int) via process().
    2. Validate columns is non-empty and degree >= 2.
    3. Raise ``NotImplementedError``.

Math:
    new_features = {col_i * col_j * ... (d terms) | d in 2..degree, cols from columns}

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class PolynomialFeatures(Knot):
    """Polynomial / interaction feature expansion; not implemented, raises."""

    def __init__(
        self,
        *,
        split: Knot,
        columns: Knot | Sequence[str],
        degree: Knot | int = 2,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(split=split, columns=columns, degree=degree, _config=_config, **kwargs)

    async def process(
        self,
        split: SplitManifest,
        columns: Sequence[str] = (),
        degree: int = 2,
        **_: Any,
    ) -> SplitManifest:
        """Expand the configured columns; validates, then raises.

        Args:
            split: SplitManifest whose partitions receive the new polynomial feature names.
            columns: Non-empty sequence of base feature column names.
            degree: Polynomial degree; must be an int >= 2.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If columns is empty or any element is empty.
            TypeError: If degree is not an int.
            ValueError: If degree < 2.
            NotImplementedError: Always, once inputs validate.
        """
        column_tuple = tuple(columns)
        if not column_tuple:
            raise ValueError("PolynomialFeatures: columns must be non-empty")
        for column in column_tuple:
            if not isinstance(column, str) or not column:
                raise ValueError("PolynomialFeatures: every column name must be a non-empty string")
        if not isinstance(degree, int):
            raise TypeError("PolynomialFeatures: degree must be an int")
        if degree < 2:
            raise ValueError("PolynomialFeatures: degree must be >= 2")
        raise NotImplementedError(
            "PolynomialFeatures: real expansion must compute the polynomial/interaction terms from the row "
            "values (e.g. scikit-learn PolynomialFeatures); a manifest holds no rows, so no synthetic result "
            "is produced"
        )
