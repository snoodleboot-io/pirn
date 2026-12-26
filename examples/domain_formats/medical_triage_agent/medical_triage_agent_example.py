"""Medical imaging triage agent — dynamic DAG over a DICOM study queue.

Processes a queue of DICOM studies through a multi-step analysis loop.
Each study is dispatched to three concurrent analysis knots (windowing,
tissue classification, anomaly detection), results are aggregated, and a
triage decision either routes the next study or terminates the run.

Pipeline shape (one iteration per study):

    StudyDispatcher ──► WindowingAnalyser   ──┐
                    ──► TissueClassifier    ──┼──► FindingsAggregator ──► TriageDecider
                    ──► AnomalyDetector     ──┘

    TriageDecider:
        → next StudyDispatcher(queue=self)   (more studies remain)
        → TriageReport(queue=self)           (queue exhausted)

Working with real DICOM data:

    Replace ``SyntheticStudies.study()`` with bytes decoded by ``DicomFormat``:

        from pirn.connectors.file_formats.dicom_format import DicomFormat

        fmt = DicomFormat()
        records = await fmt.decode(dicom_bytes)   # one record per DICOM file

    The record schema each knot expects matches DicomFormat output exactly:
        patient_id, modality, study_date, series_number,
        rows, columns, pixel_data (float32 bytes), metadata.

Run with:
    uv run python -m examples.domain_formats.medical_triage_agent
"""

from __future__ import annotations

from pathlib import Path
from typing import ClassVar

from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.tapestry import Tapestry

from examples.domain_formats.medical_triage_agent.study_dispatcher import StudyDispatcher
from examples.domain_formats.medical_triage_agent.synthetic_studies import SyntheticStudies
from examples.domain_formats.medical_triage_agent.triage_queue import TriageQueue
from examples.domain_formats.medical_triage_agent.triage_report import TriageReport
from examples.domain_formats.medical_triage_agent.triage_summary import TriageSummary


class MedicalTriageAgentExample:
    """Builds the triage tapestry and prints each study's triage decision."""

    _decision_icon: ClassVar[dict[str, str]] = {"routine": "✓", "review": "⚑", "urgent": "⚠"}

    @staticmethod
    def make_queue() -> TriageQueue:
        """Build the queue of synthetic studies from the fixed manifest."""
        studies = tuple(
            SyntheticStudies.study(sid, modality) for sid, modality in SyntheticStudies.manifest()
        )
        return TriageQueue(studies=studies)

    @staticmethod
    def build_tapestry(queue: TriageQueue | None = None, history=None) -> Tapestry:
        """Register the first dispatcher; the graph grows as the queue drains."""
        t = Tapestry(history=history)
        t.store.register(
            StudyDispatcher(
                queue=queue if queue is not None else MedicalTriageAgentExample.make_queue(),
                _config=KnotConfig(id="dispatch_0", validate_io=False),
            )
        )
        return t

    @classmethod
    async def main(cls) -> None:
        """Run the whole queue as one extensible run and print the decisions."""
        # Raw pixel bytes in intermediate knot outputs are not JSON-serialisable;
        # skip history for this example.
        queue = cls.make_queue()
        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))
        t = cls.build_tapestry(queue=queue, history=history)

        print("\n── Medical Imaging Triage Agent ──\n")
        print(f"Queue: {len(queue.studies)} studies\n")

        result = await t.run(extensible=True)

        if not result.succeeded:
            exc = result.exceptions[0] if result.exceptions else None
            print(f"FAILED: {exc.knot_id if exc else '?'}: {exc.message[:80] if exc else ''}")
            return

        final: TriageSummary = result.outputs[TriageReport.complete_id()]

        decisions: dict[str, list[str]] = {"urgent": [], "review": [], "routine": []}
        for outcome in final.outcomes:
            icon = cls._decision_icon[outcome.decision]
            tissue = outcome.tissue.primary_tissue
            wl = outcome.windowing.window_level
            ww = outcome.windowing.window_width
            print(
                f"{icon} [{outcome.decision.upper():7s}] {outcome.study_id}"
                f"  ({tissue}, WL={wl:.0f}/WW={ww:.0f})"
            )
            print(f"          {outcome.rationale}")
            decisions[outcome.decision].append(outcome.study_id)

        print(
            f"\nSummary ({final.n_studies} studies): "
            f"{len(decisions['urgent'])} urgent · "
            f"{len(decisions['review'])} review · "
            f"{len(decisions['routine'])} routine"
        )
