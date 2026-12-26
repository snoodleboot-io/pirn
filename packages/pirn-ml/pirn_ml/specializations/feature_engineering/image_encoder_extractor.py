"""``ImageEncoderExtractor`` — append a ``<image_column>_embedding``
feature to every partition of a :class:`SplitManifest` via an
:class:`ImageEncoderProvider`.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the image column rows encoded with the ImageEncoderProvider.
No synthetic result is produced.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.image_encoder_provider import ImageEncoderProvider
from pirn_ml.types.split_manifest import SplitManifest


class ImageEncoderExtractor(Knot):
    """Append a ``<image_column>_embedding`` feature to every partition; not implemented, raises ``NotImplementedError``."""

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
        image_column: str = "",
        image_encoder: ImageEncoderProvider | None = None,
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the new image embedding feature.
            image_column: Non-empty name of the image column.
            image_encoder: ImageEncoderProvider to probe.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If image_column is not a non-empty string.
            TypeError: If image_encoder is not an ImageEncoderProvider.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(image_column, str) or not image_column:
            raise ValueError("ImageEncoderExtractor: image_column must be a non-empty string")
        if not isinstance(image_encoder, ImageEncoderProvider):
            raise TypeError("ImageEncoderExtractor: image_encoder must be an ImageEncoderProvider")
        raise NotImplementedError(
            "ImageEncoderExtractor: real implementation needs the image column rows encoded with the "
            "ImageEncoderProvider; no synthetic result is produced"
        )
