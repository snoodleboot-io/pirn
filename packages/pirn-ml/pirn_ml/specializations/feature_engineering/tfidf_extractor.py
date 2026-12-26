"""``TFIDFExtractor`` — compute TF-IDF features for a text column.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the text column vectorised with TF-IDF fitted on the train rows (e.g. scikit-learn TfidfVectorizer).
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class TFIDFExtractor(Knot):
    """Append TF-IDF feature names for a text column; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        text_column: Knot | str,
        max_features: Knot | int = 100,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            text_column=text_column,
            max_features=max_features,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        text_column: str = "",
        max_features: int = 100,
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the TF-IDF feature names.
            text_column: Non-empty name of the text column to transform.
            max_features: Number of TF-IDF dimensions; must be an int >= 1.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If text_column is empty or max_features < 1.
            TypeError: If max_features is not an int.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(text_column, str) or not text_column:
            raise ValueError("TFIDFExtractor: text_column must be a non-empty string")
        if not isinstance(max_features, int):
            raise TypeError("TFIDFExtractor: max_features must be an int")
        if max_features < 1:
            raise ValueError("TFIDFExtractor: max_features must be >= 1")
        raise NotImplementedError(
            "TFIDFExtractor: real implementation needs the text column vectorised with TF-IDF fitted "
            "on the train rows (e.g. scikit-learn TfidfVectorizer); no synthetic result is produced"
        )
