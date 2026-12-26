"""``RankingEvaluator`` — Knot that computes NDCG@K, MAP@K, MRR, and
Precision@K for a recommender or ranking model.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs ranked predictions and relevance labels on the test rows to compute NDCG, MAP, MRR and precision at k.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class RankingEvaluator(Knot):
    """Compute NDCG@K, MAP@K, MRR, and Precision@K for a ranking model; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        k: Knot | int = 10,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            k=k,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        k: int = 10,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference for a ranking task.
            split: SplitManifest whose test partition contains ground-truth relevance labels.
            k: Cut-off rank; must be an int >= 1.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If k is not a valid int >= 1.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(k, int) or k < 1:
            raise ValueError("RankingEvaluator: k must be an int >= 1")
        raise NotImplementedError(
            "RankingEvaluator: real implementation needs ranked predictions and relevance labels on "
            "the test rows to compute NDCG, MAP, MRR and precision at k; no synthetic result is "
            "produced"
        )
