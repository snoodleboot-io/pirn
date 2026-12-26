"""``MitosisCounter`` — count mitotic figures across WSI tiles.

Not implemented yet. It will count mitotic figures per tile with a trained
detector (MIDOG-style) at the given confidence threshold and return a mapping
of ``(tile_x, tile_y)`` to count, the shape
:class:`PathologyFeatureExtractor` consumes. ``process()`` validates its
inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Aubreville, M., et al. (2023). MIDOG 2022 Challenge. arXiv:2301.07461.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.wsi_tile_payload import WSITilePayload


class MitosisCounter(Knot):
    """Count mitotic figures per supplied WSI tile payload. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        tiles: Knot | Sequence[WSITilePayload],
        confidence_threshold: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            tiles=tiles, confidence_threshold=confidence_threshold, _config=_config, **kwargs
        )

    async def process(
        self,
        tiles: Sequence[WSITilePayload],
        confidence_threshold: float,
        **_: Any,
    ) -> Mapping[tuple[int, int], int]:
        """Count mitotic figures in each WSI tile above the confidence threshold, keyed by tile position.

        Args:
            tiles: Sequence of WSITilePayload objects to analyse.
            confidence_threshold: Minimum detection confidence in [0, 1].

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If tiles is not a sequence or contains non-WSITilePayload items.
            ValueError: If confidence_threshold is outside [0, 1].
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(tiles, (list, tuple)):
            raise TypeError("MitosisCounter: tiles must be a list or tuple")
        for tile in tiles:
            if not isinstance(tile, WSITilePayload):
                raise TypeError("MitosisCounter: every tile must be WSITilePayload")
        if not isinstance(confidence_threshold, (int, float)):
            raise TypeError("MitosisCounter: confidence_threshold must be numeric")
        if not 0.0 <= float(confidence_threshold) <= 1.0:
            raise ValueError("MitosisCounter: confidence_threshold must be in [0, 1]")
        raise NotImplementedError(
            "MitosisCounter: real implementation needs a trained mitotic-figure detector "
            "(MIDOG-style); no synthetic result is produced"
        )
