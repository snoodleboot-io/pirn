"""``TriageReport`` — part of the ``examples.domain_formats.medical_triage_agent`` example."""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot

from examples.domain_formats.medical_triage_agent.triage_queue import TriageQueue
from examples.domain_formats.medical_triage_agent.triage_summary import TriageSummary


class TriageReport(Knot):
    _complete_id: ClassVar[str] = "triage_complete"

    """Terminal knot — surfaces outcomes without raw pixel bytes."""

    @classmethod
    def complete_id(cls) -> str:
        """Knot id under which the final summary is published."""
        return cls._complete_id

    async def process(self, queue: TriageQueue, **_: Any) -> TriageSummary:
        return TriageSummary(
            n_studies=len(queue.studies),
            outcomes=queue.outcomes,
        )
