"""``TextEmbeddingExtractor`` — wrap the core :class:`EmbeddingExtractor`
knot for a text column on every partition of a :class:`SplitManifest`.

Composition: a single :class:`EmbeddingExtractor` step appends a
``<text_column>_embedding`` feature to the train / validation / test
partitions of the upstream split.

Note:
    The inner :class:`EmbeddingExtractor` step is not implemented yet and raises
    ``NotImplementedError``, so running this pipeline raises as well.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``text_column``, and
       ``embedding_provider`` via process().
    2. Validate all inputs.
    3. Wire EmbeddingExtractor in an inner Tapestry.
    4. Run via _run_inner() and return the updated SplitManifest.


References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry

from pirn_ml.features.embedding_extractor import EmbeddingExtractor
from pirn_ml.ml_embedding_provider import MLEmbeddingProvider
from pirn_ml.types.split_manifest import SplitManifest


class TextEmbeddingExtractor(SubTapestry):
    """Append a text-column embedding feature to every split partition."""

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
        text_column: str = "",
        embedding_provider: MLEmbeddingProvider | None = None,
        **_: Any,
    ) -> Any:
        """Embed the text column via the embedding provider, append the feature to each partition, and return the updated SplitManifest.

        Args:
            split: SplitManifest whose partitions receive the new text embedding feature.
            text_column: Non-empty name of the text column to embed.
            embedding_provider: MLEmbeddingProvider instance to use for embedding.

        Returns:
            SplitManifest with ``<text_column>_embedding`` appended to every partition's feature list.

        Raises:
            ValueError: If text_column is empty.
            TypeError: If embedding_provider is not an MLEmbeddingProvider or the inner extractor does not return a SplitManifest.
        """
        if not isinstance(text_column, str) or not text_column:
            raise ValueError("TextEmbeddingExtractor: text_column must be a non-empty string")
        if not isinstance(embedding_provider, MLEmbeddingProvider):
            raise TypeError(
                "TextEmbeddingExtractor: embedding_provider must be an MLEmbeddingProvider"
            )
        split_node = Parameter(
            "split", SplitManifest, default=split, _config=KnotConfig(id="split")
        )
        return EmbeddingExtractor(
            split=split_node,
            text_column=text_column,
            embedding_provider=embedding_provider,
            _config=KnotConfig(id="embed"),
        )
