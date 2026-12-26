"""``InteractionFeatureGenerator`` — create pairwise interaction (product)
features for specified column pairs.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the row values multiplied pairwise to compute the interaction columns.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.split_manifest import SplitManifest


class InteractionFeatureGenerator(Knot):
    """Append pairwise product feature names to a SplitManifest; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        split: Knot,
        column_pairs: Knot | Sequence[tuple[str, str]],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            split=split,
            column_pairs=column_pairs,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        split: SplitManifest,
        column_pairs: Sequence[tuple[str, str]] = (),
        **_: Any,
    ) -> SplitManifest:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            split: SplitManifest whose partitions receive the interaction feature names.
            column_pairs: Non-empty sequence of (col_a, col_b) string pairs.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If column_pairs is empty or contains invalid entries.
            NotImplementedError: Always, once inputs validate.
        """
        pairs_tuple = tuple(column_pairs)
        if not pairs_tuple:
            raise ValueError("InteractionFeatureGenerator: column_pairs must be non-empty")
        for pair in pairs_tuple:
            if (
                not isinstance(pair, (tuple, list))
                or len(pair) != 2
                or not isinstance(pair[0], str)
                or not pair[0]
                or not isinstance(pair[1], str)
                or not pair[1]
            ):
                raise ValueError(
                    "InteractionFeatureGenerator: each column pair must be a "
                    "tuple of two non-empty strings"
                )
        raise NotImplementedError(
            "InteractionFeatureGenerator: real implementation needs the row values multiplied "
            "pairwise to compute the interaction columns; no synthetic result is produced"
        )
