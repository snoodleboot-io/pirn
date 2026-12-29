from __future__ import annotations

import asyncio
import importlib.metadata
import socket
import sys
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from pirn.core.content_hasher import ContentHasher
from pirn.core.knot_lineage import KnotLineage
from pirn.core.knot_source_record import KnotSourceRecord
from pirn.core.run_nesting import RunNesting
from pirn.core.run_outputs import RunOutputs
from pirn.core.run_result import RunResult
from pirn.managers.exception_manager import ExceptionManager
from pirn.managers.status_manager import StatusManager


class RunContext:
    """Live, run-scoped services carried through the engine."""

    def __init__(
        self,
        run_id: str,
        terminals_requested: list[str],
        dispatcher_name: str,
        parameters: dict[str, Any] | None = None,
        traceback_filter: Callable[[str], str] | None = None,
        actor: str | None = None,
        environment: dict[str, str] | None = None,
        trigger: str | None = None,
        parent_run_id: str | None = None,
        parent_knot_id: str | None = None,
        nesting: RunNesting | None = None,
        *,
        vcs_commit: str,
    ) -> None:
        """Start the run-scoped state for run *run_id*.

        ``vcs_commit`` is the calling project's git commit, recorded in
        ``runtime_info``.  It is passed in rather than looked up here because
        looking it up runs git: the engine resolves it with
        ``VcsCommitResolver.resolve``, which never blocks the event loop, and
        ``""`` records that it is unknown.
        """
        self.run_id = run_id
        self.terminals_requested = terminals_requested
        self.dispatcher_name = dispatcher_name
        self.parameters: dict[str, Any] = parameters or {}
        self.status = StatusManager(run_id)
        self.exceptions = ExceptionManager(run_id, traceback_filter=traceback_filter)
        self.lineage: list[KnotLineage] = []
        self.skipped: list[str] = []
        # The run's scheduled ``on_status`` deliveries
        # (EmitterFanout.subscribe_emitters_to_status). Held until the engine
        # awaits them all before the run finishes
        # (EmitterFanout.drain_status_deliveries), so a RAISE-policy failure
        # fails the run and no delivery is left pending on the loop.  An
        # insertion-ordered set (dict keys): a delivery that finishes cleanly
        # removes itself in O(1), and the drain still sees the rest in the
        # order they were scheduled.
        self.emitter_tasks: dict[asyncio.Task[None], None] = {}
        # Deduplicated source snapshots keyed by source_hash — populated
        # during the run, persisted after finalization.
        self.knot_sources: dict[str, KnotSourceRecord] = {}
        self.started_at = datetime.now(UTC)
        self.parent_run_id = parent_run_id
        self.parent_knot_id = parent_knot_id
        # Where this run sits in the nested-run tree (depth, enclosing run
        # ids, container path, active cap).  A root run's frame by default.
        self.nesting: RunNesting = nesting if nesting is not None else RunNesting()

        # 7 W's — Who, Where, Why
        self.actor = actor
        self.trigger = trigger
        self.environment: dict[str, str] = {"hostname": socket.gethostname(), **(environment or {})}

        # By What Means — populated at run construction time
        import cloudpickle

        self.runtime_info: dict[str, str] = {
            "python_version": sys.version,
            "pirn_version": self._pkg_version("pirn"),
            "cloudpickle_version": self._pkg_version("cloudpickle"),
            "cloudpickle_pickle_protocol": str(cloudpickle.DEFAULT_PROTOCOL),
            "platform": sys.platform,
            "vcs_commit": vcs_commit,
            # Which canonical form produced this run's hashes (PIR-904).
            "pirn_canonical_version": str(ContentHasher.canonical_version),
        }

    @staticmethod
    def _pkg_version(name: str) -> str:
        """Return the installed version of *name*, or "unknown" if absent."""
        try:
            return importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            return "unknown"

    def add_lineage(self, record: KnotLineage) -> None:
        self.lineage.append(record)

    def add_knot_source(self, record: KnotSourceRecord) -> None:
        self.knot_sources.setdefault(record.source_hash, record)

    def finalize(self, outputs: RunOutputs) -> RunResult:
        return RunResult(
            run_id=self.run_id,
            run_path=self.nesting.run_path(self.run_id),
            parent_run_id=self.parent_run_id,
            parent_knot_id=self.parent_knot_id,
            terminals_requested=self.terminals_requested,
            outputs=outputs,
            skipped=self.skipped,
            exceptions=self.exceptions.report(),
            lineage=list(self.lineage),
            status_events=self.status.events(),
            started_at=self.started_at,
            finished_at=datetime.now(UTC),
            dispatcher=self.dispatcher_name,
            actor=self.actor,
            environment=self.environment,
            trigger=self.trigger,
            runtime_info=self.runtime_info,
        )
