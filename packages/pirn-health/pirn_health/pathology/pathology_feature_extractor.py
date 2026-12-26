"""``PathologyFeatureExtractor`` — compose per-tile pathology features.

Combines per-tile cell counts and per-tile mitosis counts into feature dicts
carrying ``cell_count``, ``mitosis_count`` and ``mitosis_density`` (mitoses
per cell). A single total mitosis count is not accepted: it cannot be
attributed to tiles. It computes no morphometric, intensity or texture
descriptors.

Algorithm:
    1. Validate cell_counts and mitosis_counts are Mappings keyed by tile.
    2. Require a mitosis count for every tile in cell_counts.
    3. For each tile compute cell_count, mitosis_count, and mitosis_density.

Math:
    Mitosis density per tile:

    $$\\rho_t = \\frac{M_t}{\\max(N_t, 1)}$$

    where M_t is the mitosis count and N_t is the cell count.

References:
    - Tellez, D., et al. (2018). Whole-Slide Mitosis Detection. IEEE TMI.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class PathologyFeatureExtractor(Knot):
    """Combine cell- and mitosis-counts into per-tile feature vectors."""

    def __init__(
        self,
        *,
        cell_counts: Knot | Mapping[tuple[int, int], int],
        mitosis_counts: Knot | Mapping[tuple[int, int], int],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            cell_counts=cell_counts,
            mitosis_counts=mitosis_counts,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        cell_counts: Mapping[tuple[int, int], int],
        mitosis_counts: Mapping[tuple[int, int], int],
        **_: Any,
    ) -> Mapping[tuple[int, int], Mapping[str, float | int]]:
        """Combine per-tile cell counts and mitosis counts into feature vectors.

        Args:
            cell_counts: Mapping of (tile_x, tile_y) coordinate to cell count.
            mitosis_counts: Mapping of (tile_x, tile_y) coordinate to mitotic-figure count.

        Returns:
            Mapping of (tile_x, tile_y) coordinate to a feature dict containing
            ``cell_count``, ``mitosis_count``, and ``mitosis_density``.

        Raises:
            TypeError: If cell_counts or mitosis_counts is not a Mapping.
            ValueError: If a tile in cell_counts has no mitosis count.
        """
        if not isinstance(cell_counts, Mapping):
            raise TypeError("PathologyFeatureExtractor: cell_counts must be a Mapping")
        if not isinstance(mitosis_counts, Mapping):
            raise TypeError("PathologyFeatureExtractor: mitosis_counts must be a Mapping")
        features: dict[tuple[int, int], Mapping[str, float | int]] = {}
        for position, count in cell_counts.items():
            if position not in mitosis_counts:
                raise ValueError(
                    f"PathologyFeatureExtractor: tile {position!r} has no mitosis count"
                )
            cell_count = int(count)
            mitosis_count = int(mitosis_counts[position])
            features[position] = {
                "cell_count": cell_count,
                "mitosis_count": mitosis_count,
                "mitosis_density": mitosis_count / max(cell_count, 1),
            }
        return features
