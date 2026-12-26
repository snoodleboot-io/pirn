"""``SingleCellClusterer`` — single-cell clustering (Leiden / Louvain).

Not implemented yet. It will cluster the cells with Leiden or Louvain
community detection at the given resolution (scanpy). ``process()``
validates its inputs and then raises ``NotImplementedError``; no synthetic
result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Wolf et al. (2018) SCANPY: large-scale single-cell gene expression data analysis.
    - Traag et al. (2019) From Louvain to Leiden: guaranteeing well-connected communities.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class SingleCellClusterer(Knot):
    """Cluster single cells from a count matrix path. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        count_matrix_path: Knot | str,
        cell_ids: Knot | Sequence[str],
        resolution: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            count_matrix_path=count_matrix_path,
            cell_ids=cell_ids,
            resolution=resolution,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        count_matrix_path: str,
        cell_ids: Sequence[str],
        resolution: float,
        **_: Any,
    ) -> Mapping[str, int]:
        """Cluster cells from the count matrix at the configured resolution and return a cell-id-to-cluster mapping.

        Args:
            count_matrix_path: Non-empty path to the count matrix file.
            cell_ids: List or tuple of cell identifier strings.
            resolution: Positive numeric clustering resolution.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If count_matrix_path is empty or resolution is not positive.
            TypeError: If cell_ids is not list/tuple or contains non-strings, or resolution is not numeric.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(count_matrix_path, str) or not count_matrix_path:
            raise ValueError("SingleCellClusterer: count_matrix_path must be non-empty string")
        if not isinstance(cell_ids, (list, tuple)):
            raise TypeError("SingleCellClusterer: cell_ids must be list/tuple")
        for cell in cell_ids:
            if not isinstance(cell, str):
                raise TypeError("SingleCellClusterer: every cell id must be a string")
        if not isinstance(resolution, (int, float)):
            raise TypeError("SingleCellClusterer: resolution must be numeric")
        if float(resolution) <= 0.0:
            raise ValueError("SingleCellClusterer: resolution must be positive")
        raise NotImplementedError(
            "SingleCellClusterer: real implementation needs scanpy (neighbour graph plus Leiden / "
            "Louvain clustering) on the count matrix; no synthetic result is produced"
        )
