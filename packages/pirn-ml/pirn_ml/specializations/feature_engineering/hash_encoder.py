"""``HashEncoder`` — hash categorical values into a fixed-size binary vector.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the categorical values hashed into n_components buckets (e.g. scikit-learn FeatureHasher).
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class HashEncoder(Knot):
    """Hash a categorical column into a fixed-size binary feature vector; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        categorical_column: Knot | str,
        n_components: Knot | int = 8,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            categorical_column=categorical_column,
            n_components=n_components,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        categorical_column: str = "",
        n_components: int = 8,
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the new hash feature names.
            categorical_column: Non-empty name of the categorical column to encode.
            n_components: Number of hash buckets; must be an int >= 1.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If categorical_column is empty or n_components < 1.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(categorical_column, str) or not categorical_column:
            raise ValueError("HashEncoder: categorical_column must be a non-empty string")
        if not isinstance(n_components, int):
            raise TypeError("HashEncoder: n_components must be an int")
        if n_components < 1:
            raise ValueError("HashEncoder: n_components must be >= 1")
        raise NotImplementedError(
            "HashEncoder: real implementation needs the categorical values hashed into n_components "
            "buckets (e.g. scikit-learn FeatureHasher); no synthetic result is produced"
        )
