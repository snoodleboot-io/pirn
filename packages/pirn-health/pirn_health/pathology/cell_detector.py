"""``CellDetector`` — detect cells (nuclei) per WSI tile.

Not implemented yet. It will detect nuclei per tile with a trained model
(StarDist / HoVerNet / Cellpose) and return the per-tile counts.
``process()`` validates its inputs and then raises ``NotImplementedError``;
no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Schmidt, U., et al. (2018). Cell Detection with Star-convex Polygons. MICCAI.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.wsi_tile_payload import WSITilePayload


class CellDetector(Knot):
    """Detect cells per WSI tile and return per-tile counts. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        tiles: Knot | Sequence[WSITilePayload],
        model_name: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(tiles=tiles, model_name=model_name, _config=_config, **kwargs)

    async def process(
        self,
        tiles: Sequence[WSITilePayload],
        model_name: str,
        **_: Any,
    ) -> Mapping[tuple[int, int], int]:
        """Detect cells in each WSI tile using the configured model.

        Args:
            tiles: Sequence of WSITilePayload objects to process.
            model_name: Name of the cell-detection model to use.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If tiles is not a sequence or contains non-WSITilePayload items.
            ValueError: If model_name is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(tiles, (list, tuple)):
            raise TypeError("CellDetector: tiles must be a list or tuple")
        for tile in tiles:
            if not isinstance(tile, WSITilePayload):
                raise TypeError("CellDetector: every tile must be WSITilePayload")
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("CellDetector: model_name must be a non-empty string")
        raise NotImplementedError(
            "CellDetector: real implementation needs a trained nucleus detector (StarDist, "
            "HoVerNet or Cellpose); no synthetic result is produced"
        )
