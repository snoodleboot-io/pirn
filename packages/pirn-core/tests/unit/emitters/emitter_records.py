"""Real ``StatusEvent`` / ``KnotLineage`` / ``RunResult`` values for emitter tests.

Emitters encode what they send with ``RunRecordJson`` (PIR-888), which needs a
real pydantic model; a ``MagicMock`` with a stubbed ``model_dump_json`` would
only test the stub.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pirn.core.knot_lineage import KnotLineage
from pirn.core.run_result import RunResult
from pirn.managers.exception_record import ExceptionRecord
from pirn.managers.knot_state import KnotState
from pirn.managers.status_event import StatusEvent


class EmitterRecords:
    """Factories for the three records an emitter receives."""

    moment = datetime(2026, 12, 11, 12, 0, tzinfo=UTC)

    @staticmethod
    def status_event(extra: dict[str, Any] | None = None) -> StatusEvent:
        return StatusEvent(
            run_id="r1",
            knot_id="k1",
            state=KnotState.SUCCEEDED,
            occurred_at=EmitterRecords.moment,
            extra={} if extra is None else extra,
        )

    @staticmethod
    def lineage(extra: dict[str, Any] | None = None) -> KnotLineage:
        return KnotLineage(
            run_id="r1",
            knot_id="k1",
            knot_class="tests.K",
            knot_config_hash="c",
            output_hash="sha256:o",
            outcome="ok",
            dispatcher="LocalDispatcher",
            started_at=EmitterRecords.moment,
            finished_at=EmitterRecords.moment,
            extra={} if extra is None else extra,
        )

    @staticmethod
    def run_result(outputs: dict[str, Any] | None = None, *, succeeded: bool = True) -> RunResult:
        failures = (
            []
            if succeeded
            else [
                ExceptionRecord(
                    id="exc-1",
                    run_id="r1",
                    knot_id="k1",
                    exc_type="ValueError",
                    message="boom",
                    traceback_text="",
                    occurred_at=EmitterRecords.moment,
                )
            ]
        )
        return RunResult(
            run_id="r1",
            exceptions=failures,
            terminals_requested=["k1"],
            outputs={"k1": 1} if outputs is None else outputs,
            started_at=EmitterRecords.moment,
            finished_at=EmitterRecords.moment,
            dispatcher="LocalDispatcher",
        )
