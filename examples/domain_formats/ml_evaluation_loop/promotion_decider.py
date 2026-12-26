"""``PromotionDecider`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from examples.domain_formats.ml_evaluation_loop.evaluation_queue import EvaluationQueue
from examples.domain_formats.ml_evaluation_loop.evaluation_thresholds import EvaluationThresholds
from examples.domain_formats.ml_evaluation_loop.model_evaluator import ModelEvaluator
from examples.domain_formats.ml_evaluation_loop.model_metrics import ModelMetrics
from examples.domain_formats.ml_evaluation_loop.promotion_decision import PromotionDecision
from examples.domain_formats.ml_evaluation_loop.registry_report import RegistryReport


class PromotionDecider(Knot):
    """Decide promote/reject; register next ModelEvaluator or RegistryReport."""

    async def process(
        self, metrics: ModelMetrics, queue: EvaluationQueue, **_: Any
    ) -> PromotionDecision:
        reasons: list[str] = []
        if metrics.accuracy < EvaluationThresholds.accuracy_threshold():
            reasons.append(
                f"accuracy {metrics.accuracy:.3f} < {EvaluationThresholds.accuracy_threshold()}"
            )
        if not metrics.passes_latency_sla:
            reasons.append(
                f"p99 latency {metrics.latency_p99_ms:.1f}ms >= {EvaluationThresholds.latency_sla_ms()}ms SLA"
            )
        if not metrics.passes_memory_sla:
            reasons.append(
                f"memory {metrics.memory_mb:.1f}MB >= {EvaluationThresholds.memory_sla_mb()}MB SLA"
            )

        promoted = len(reasons) == 0
        reason = "all thresholds met" if promoted else "; ".join(reasons)

        decision = PromotionDecision(
            model_id=metrics.model_id,
            promoted=promoted,
            reason=reason,
            metrics=metrics,
        )

        new_decisions = (*queue.decisions, decision)
        new_queue = queue.evolve(
            model_idx=queue.model_idx + 1,
            decisions=new_decisions,
        )

        store = Tapestry.current_store()
        if store is None:
            return decision

        if not new_queue.done:
            next_evaluator = ModelEvaluator(
                queue=new_queue,
                _config=KnotConfig(id=ModelEvaluator.evaluator_id(new_queue), validate_io=False),
            )
            store.register(next_evaluator)
        else:
            store.register(
                RegistryReport(
                    queue=new_queue,
                    _config=KnotConfig(id=RegistryReport.complete_id(), validate_io=False),
                )
            )

        return decision
