"""``NLGEvaluator`` — Knot that computes BLEU, ROUGE-L, and BERTScore
for generated text versus reference strings.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs generated and reference texts scored with BLEU, ROUGE-L and BERTScore (e.g. sacrebleu, rouge-score, bert-score).
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class NLGEvaluator(Knot):
    """Compute BLEU, ROUGE-L, and BERTScore for a text generation model; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        metrics: Knot | Sequence[str] | None = None,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            metrics=metrics,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        metrics: Sequence[str] | None = None,
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference for a text generation task.
            split: SplitManifest whose test partition contains (generated, reference) text pairs.
            metrics: Sequence of metric names to compute; defaults to all three NLG metrics.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any requested metric is not in the allowed set.
            NotImplementedError: Always, once inputs validate.
        """
        allowed = {"bleu", "rouge_l", "bert_score"}
        selected: tuple[str, ...] = (
            tuple(metrics) if metrics is not None else ("bleu", "rouge_l", "bert_score")
        )
        for m in selected:
            if m not in allowed:
                raise ValueError(f"NLGEvaluator: metric {m!r} not in {allowed}")
        raise NotImplementedError(
            "NLGEvaluator: real implementation needs generated and reference texts scored with BLEU, "
            "ROUGE-L and BERTScore (e.g. sacrebleu, rouge-score, bert-score); no synthetic result is "
            "produced"
        )
