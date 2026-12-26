"""``NGramExtractor`` — extract character or word n-grams from a text column.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the text column tokenised into character or word n-grams (e.g. scikit-learn CountVectorizer).
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class NGramExtractor(Knot):
    """Append n-gram feature names for a text column; not implemented, raises ``NotImplementedError``."""

    valid_analyzers: ClassVar[frozenset[str]] = frozenset({"char", "word"})

    def __init__(
        self,
        *,
        split: Knot,
        text_column: Knot | str,
        n: Knot | int = 2,
        analyzer: Knot | str = "word",
        max_features: Knot | int = 50,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            text_column=text_column,
            n=n,
            analyzer=analyzer,
            max_features=max_features,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        text_column: str = "",
        n: int = 2,
        analyzer: str = "word",
        max_features: int = 50,
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the n-gram feature names.
            text_column: Non-empty name of the text column.
            n: N-gram size; must be an int >= 1.
            analyzer: Must be one of {"char", "word"}.
            max_features: Number of n-gram dimensions; must be an int >= 1.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any input fails validation.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(text_column, str) or not text_column:
            raise ValueError("NGramExtractor: text_column must be a non-empty string")
        if not isinstance(n, int):
            raise TypeError("NGramExtractor: n must be an int")
        if n < 1:
            raise ValueError("NGramExtractor: n must be >= 1")
        if analyzer not in self.valid_analyzers:
            raise ValueError(
                f"NGramExtractor: analyzer must be one of {sorted(self.valid_analyzers)}"
            )
        if not isinstance(max_features, int):
            raise TypeError("NGramExtractor: max_features must be an int")
        if max_features < 1:
            raise ValueError("NGramExtractor: max_features must be >= 1")
        raise NotImplementedError(
            "NGramExtractor: real implementation needs the text column tokenised into character or "
            "word n-grams (e.g. scikit-learn CountVectorizer); no synthetic result is produced"
        )
