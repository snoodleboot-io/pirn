"""``DeltaWriteWindow`` — one document's delta store operations, run inside its group budget.

:class:`~pirn_agents.specializations.document_processing.incremental.incremental_upserter.IncrementalUpserter`
hands this window the store writes and deletes of one document's delta. They
run concurrently, but every operation in flight beyond the first holds a slot
of the run's own admission gate, taken with the calling knot's identity — so
the writes count against the same ``ConcurrencyLimits`` group (and run-wide
``max_in_flight``) as the knot that issued them. Nothing new is asked of
pirn-core: the window reads the gate from ``ExecutionPlane.current()`` and
uses its public ``current_limit`` / ``try_admit`` / ``release``, and runs the
operations through core's own ``FanOutWindow``, the scheduler ``Map``
fan-outs use.

Algorithm:
    1. *Budget.* Inside a run, with the calling knot given: the cap is the
       gate's live limit for the knot's ``concurrency_group``. Outside a run,
       with no knot, or when that group has no limit, the cap is
       :attr:`DeltaWriteWindow.default_limit`.
    2. *Slots.* The calling knot already holds one slot for itself, so the
       first operation in flight runs in it. Up to ``min(cap, n) - 1`` more
       slots are taken with ``gate.try_admit(knot)``, *without waiting*: a
       refusal means the group (or the run) is full, and the window simply
       runs with the slots it has. Never waiting is what makes this
       deadlock-free — every document can always make progress in the slot it
       was admitted with, even when ``max_concurrency`` documents hold every
       slot of the group.
    3. *Run.* ``FanOutWindow`` runs the ``n`` operations with at most
       ``1 + extra slots`` in flight, starting each only when a slot is free.
       The first failure in operation order cancels and drains the rest and
       is raised; no task outlives the window.
    4. *Release.* Every extra slot goes back to the gate in a ``finally``, on
       success, failure and cancellation alike.

    ```text
    cap   = gate.current_limit(knot.group) or default_limit   # 8
    extra = [t for t in try_admit(knot) up to min(cap, n) - 1 times, stop at None]
    run n operations, at most 1 + len(extra) at a time; first failure cancels the rest
    release every t in extra
    ```

So the in-flight operations of one document never exceed its group's limit,
and the writes of all documents together never exceed it either: a slot a
write holds is a slot no other document or write can take.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Mapping, Sequence
from typing import TYPE_CHECKING, Any, ClassVar

from pirn.core.execution_plane import ExecutionPlane
from pirn.core.fan_out_window import FanOutWindow

if TYPE_CHECKING:
    from pirn.core.knot import Knot
    from pirn.engine.admission.admission import Admission
    from pirn.engine.admission.admission_ticket import AdmissionTicket


class DeltaWriteWindow:
    """Run one document's delta store operations concurrently, inside the caller's budget."""

    #: The cap when no group limit applies. It equals the default
    #: ``max_concurrency`` of ``IngestionPipeline`` — the documents one ingest
    #: run handles at once — so a lone upsert outside a capped group never has
    #: more store operations in flight than the pipeline would have documents.
    #: Small enough not to trip per-client connection pools (httpx and most
    #: vector-store clients allow 10 or more), large enough that a 5 ms store
    #: round trip stops dominating a re-index of a few hundred chunks.
    default_limit: ClassVar[int] = 8

    def __init__(self, knot: Knot | None) -> None:
        """Bind the window to the knot whose group the operations count against.

        Args:
            knot: The knot calling the upserter — its own ``self`` — or
                ``None`` when there is none, in which case only
                :attr:`default_limit` bounds the operations.
        """
        self._knot = knot

    async def run(self, operations: Sequence[Callable[[], Awaitable[object]]]) -> None:
        """Run every operation, at most the budget's worth at a time.

        Args:
            operations: Zero-argument callables, each returning the awaitable
                of one store write or delete.

        Raises:
            BaseException: The failure of the earliest failing operation, in
                operation order, once every operation still running has been
                cancelled and drained; or the cancellation of the caller's own
                task, once the operations have wound down.
        """
        if not operations:
            return
        knot = self._knot
        plane = ExecutionPlane.current()
        gate = plane.gate if plane is not None and knot is not None else None
        wanted = min(self._cap(gate, knot), len(operations))
        extra: list[AdmissionTicket] = []
        if gate is not None and knot is not None:
            extra = self._take_slots(gate, knot, wanted - 1)
        try:
            window = FanOutWindow(
                ({"operation": operation} for operation in operations),
                len(operations),
                wanted if gate is None else 1 + len(extra),
                self._run_one,
            )
            await window.run()
        finally:
            if gate is not None:
                for ticket in extra:
                    gate.release(ticket)

    @classmethod
    def _cap(cls, gate: Admission | None, knot: Knot | None) -> int:
        """The live limit of ``knot``'s group on ``gate``, else :attr:`default_limit`."""
        if gate is None or knot is None:
            return cls.default_limit
        group = knot.config.concurrency_group
        limit = gate.current_limit(group) if group is not None else None
        return limit if limit is not None else cls.default_limit

    @staticmethod
    def _take_slots(gate: Admission, knot: Knot, wanted: int) -> list[AdmissionTicket]:
        """Take up to ``wanted`` more slots for ``knot``, without waiting for any.

        A gate that raises part-way (it cannot for a knot it already admitted)
        gets back every slot taken so far before the error propagates.
        """
        taken: list[AdmissionTicket] = []
        try:
            while len(taken) < wanted:
                ticket = gate.try_admit(knot)
                if ticket is None:
                    break
                taken.append(ticket)
        except BaseException:
            for ticket in taken:
                gate.release(ticket)
            raise
        return taken

    @staticmethod
    async def _run_one(call: Mapping[str, Any], window: FanOutWindow) -> None:
        """Run one operation in the slot the window started it with."""
        try:
            await call["operation"]()
        finally:
            window.release_slot()
