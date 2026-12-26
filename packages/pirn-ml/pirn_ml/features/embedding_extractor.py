"""``EmbeddingExtractor`` — embed a text column of a :class:`SplitManifest`.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will embed the text column's rows with
the configured :class:`MLEmbeddingProvider`. Appending a ``<column>_embedding``
name to the manifests would claim a column that was never computed, so no
synthetic result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``text_column`` (str), and
       ``embedding_provider`` (MLEmbeddingProvider) via process().
    2. Validate text_column is non-empty and embedding_provider is the right type.
    3. Raise ``NotImplementedError``.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.ml_embedding_provider import MLEmbeddingProvider
from pirn_ml.types.split_manifest import SplitManifest


class EmbeddingExtractor(Knot):
    """Text-embedding feature extractor; not implemented, raises."""

    def __init__(
        self,
        *,
        split: Knot,
        text_column: Knot | str,
        embedding_provider: Knot | MLEmbeddingProvider,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            text_column=text_column,
            embedding_provider=embedding_provider,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        text_column: str,
        embedding_provider: MLEmbeddingProvider,
        **_: Any,
    ) -> SplitManifest:
        """Embed the text column; validates, then raises.

        Args:
            split: SplitManifest whose partitions receive the new embedding feature.
            text_column: Non-empty name of the text column to embed.
            embedding_provider: MLEmbeddingProvider used to probe and embed the column.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If text_column is empty.
            TypeError: If embedding_provider is not an MLEmbeddingProvider.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(text_column, str) or not text_column:
            raise ValueError("EmbeddingExtractor: text_column must be a non-empty string")
        if not isinstance(embedding_provider, MLEmbeddingProvider):
            raise TypeError("EmbeddingExtractor: embedding_provider must be an MLEmbeddingProvider")
        raise NotImplementedError(
            "EmbeddingExtractor: real embedding must read the text column's rows and embed them with the "
            "provider; a manifest holds no rows, so no synthetic result is produced"
        )
