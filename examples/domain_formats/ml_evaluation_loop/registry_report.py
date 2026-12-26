"""``RegistryReport`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot

from examples.domain_formats.ml_evaluation_loop.evaluation_queue import EvaluationQueue
from examples.domain_formats.ml_evaluation_loop.evaluation_report import EvaluationReport


class RegistryReport(Knot):
    _complete_id: ClassVar[str] = "registry_complete"

    """Terminal knot — surfaces the final EvaluationReport."""

    @classmethod
    def complete_id(cls) -> str:
        """Knot id under which the final report is published."""
        return cls._complete_id

    async def process(self, queue: EvaluationQueue, **_: Any) -> EvaluationReport:
        promoted = [d.model_id for d in queue.decisions if d.promoted]
        rejected = [d.model_id for d in queue.decisions if not d.promoted]
        return EvaluationReport(
            n_models=len(queue.decisions),
            promoted=promoted,
            rejected=rejected,
            decisions=queue.decisions,
        )
