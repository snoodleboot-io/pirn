"""``ImageEmbeddingExtractor`` — embed an image column of a :class:`SplitManifest`.

Not implemented yet. ``process()`` validates its arguments and then raises
``NotImplementedError``. The real knot will encode the image column's rows
with the configured :class:`ImageEncoderProvider`. Appending a
``<column>_embedding`` name to the manifests would claim a column that was
never computed, so no synthetic result is produced.

Algorithm:
    1. Receive ``split`` (SplitManifest), ``image_column`` (str), and
       ``image_encoder`` (ImageEncoderProvider) via process().
    2. Validate image_column is non-empty and image_encoder has the right type.
    3. Raise ``NotImplementedError``.

References:
    N/A — pirn-native implementation.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.image_encoder_provider import ImageEncoderProvider
from pirn_ml.types.split_manifest import SplitManifest


class ImageEmbeddingExtractor(Knot):
    """Image-embedding feature extractor; not implemented, raises."""

    def __init__(
        self,
        *,
        split: Knot,
        image_column: Knot | str,
        image_encoder: Knot | ImageEncoderProvider,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            image_column=image_column,
            image_encoder=image_encoder,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        image_column: str,
        image_encoder: ImageEncoderProvider,
        **_: Any,
    ) -> SplitManifest:
        """Embed the image column; validates, then raises.

        Args:
            split: SplitManifest whose partitions receive the new image embedding feature.
            image_column: Non-empty name of the image column to embed.
            image_encoder: ImageEncoderProvider used to probe and encode the column.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If image_column is empty.
            TypeError: If image_encoder is not an ImageEncoderProvider.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(image_column, str) or not image_column:
            raise ValueError("ImageEmbeddingExtractor: image_column must be a non-empty string")
        if not isinstance(image_encoder, ImageEncoderProvider):
            raise TypeError(
                "ImageEmbeddingExtractor: image_encoder must be an ImageEncoderProvider"
            )
        raise NotImplementedError(
            "ImageEmbeddingExtractor: real embedding must read the image column's rows and encode them with "
            "the encoder; a manifest holds no rows, so no synthetic result is produced"
        )
