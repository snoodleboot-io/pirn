"""``EvaluationQueue`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from dataclasses import dataclass, replace

from examples.domain_formats.ml_evaluation_loop.model_artifact import ModelArtifact
from examples.domain_formats.ml_evaluation_loop.promotion_decision import PromotionDecision


@dataclass(frozen=True)
class EvaluationQueue:
    models: tuple[ModelArtifact, ...]
    model_idx: int = 0
    decisions: tuple[PromotionDecision, ...] = ()

    @property
    def done(self) -> bool:
        return self.model_idx >= len(self.models)

    @property
    def current_model(self) -> ModelArtifact:
        return self.models[self.model_idx]

    def evolve(self, **changes) -> EvaluationQueue:
        return replace(self, **changes)
