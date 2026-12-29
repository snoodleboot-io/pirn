from __future__ import annotations

from collections import deque
from threading import Lock
from typing import TYPE_CHECKING, ClassVar, TypeVar

from pirn.backends.base.run_history import RunHistory
from pirn.backends.base.run_record_json import RunRecordJson
from pirn.backends.base.run_retention import RunRetention

if TYPE_CHECKING:
    from pirn.core.knot_lineage import KnotLineage
    from pirn.core.knot_source_record import KnotSourceRecord
    from pirn.core.run_result import RunResult

#: An index entry: a ``RunResult`` or a ``KnotLineage`` row.
T = TypeVar("T")


class InMemoryHistory(RunHistory):
    """In-memory RunHistory.

    Stores RunResult objects keyed by run_id, plus indexes of lineage
    records by output_hash, input_hash, and knot_id.

    Being ephemeral, it keeps a **bounded** window: past ``max_runs`` the oldest
    run is evicted along with its lineage index entries.  The bound is declared
    via :attr:`retention` rather than inferred from the class, so a caller that
    would otherwise grow history without limit can record against it safely
    instead of being skipped.  ``LoopSubTapestry`` is the case that needs this —
    an open-ended conversational loop records one child run per turn.  See
    PIR-765.

    The default ceiling is high enough that ordinary pipelines never reach it;
    it is a guard against unbounded growth, not a working-set limit.

    **Hashes, not values (PIR-904).**  A recorded run is kept with its
    ``outputs`` as hashes only (:meth:`RunOutputs.hashes_only
    <pirn.core.run_outputs.RunOutputs.hashes_only>`), still reading through the
    run's ``DataStore``: ``get_run(...).outputs[k]`` fetches the value by hash,
    and raises :class:`~pirn.exceptions.output_not_retained_error.OutputNotRetainedError`
    once that store has evicted it.  Before, every retained run pinned every
    one of its live values — a default ``Tapestry()`` with a 1 MiB output kept
    ~10 GB before its run ceiling evicted anything.

    **Round trip.**  ``round_trip=True`` makes this store behave exactly like
    a persistent one (SQLite, DuckDB, Postgres): each run is encoded as
    :class:`~pirn.backends.base.run_record_json.RunRecordJson` and parsed back
    before it is stored, so its ``outputs`` carry hashes and no store at all,
    and typed values come from ``DataStore.get(lineage.output_hash)`` (or
    ``RunResult.reading_values_from(store)``).  It is off by default, so
    production pays nothing; the test suites turn it on everywhere through
    :attr:`default_round_trip` (PIR-878).
    """

    #: Default retained-run ceiling.  Sized so normal use never evicts.
    default_max_runs: ClassVar[int] = 10_000
    #: Whether a store built without an explicit ``round_trip`` round-trips its
    #: runs.  ``False`` in production; the test suites' conftest sets it so
    #: every in-memory history reads back what a persistent backend would.
    default_round_trip: ClassVar[bool] = False

    def __init__(self, *, max_runs: int | None = None, round_trip: bool | None = None) -> None:
        """Initialise the store.

        Args:
            max_runs: Retained-run ceiling.  Defaults to
                :attr:`default_max_runs`.  Pass an explicit value to tighten it
                for a long-running session.
            round_trip: Store each run as its ``RunRecordJson`` form read back
                through ``RunResult.model_validate_json``, as a persistent
                backend does, instead of the live object.  Defaults to
                :attr:`default_round_trip`.
        """
        if max_runs is not None and max_runs <= 0:
            raise ValueError(f"InMemoryHistory: max_runs must be positive, got {max_runs!r}")
        self._max_runs: int = InMemoryHistory.default_max_runs if max_runs is None else max_runs
        self._round_trip: bool = (
            InMemoryHistory.default_round_trip if round_trip is None else bool(round_trip)
        )
        self._runs: dict[str, RunResult] = {}
        # Every index bucket is a deque in recording order.  Runs are evicted
        # oldest first, so an evicted run's entries are at the left end of each
        # bucket they are in: removing one is a popleft, not a rebuild of the
        # bucket (whose length grows with ``max_runs``).
        self._lineage_by_output: dict[str, deque[KnotLineage]] = {}
        self._lineage_by_input: dict[str, deque[KnotLineage]] = {}
        self._lineage_by_knot: dict[str, deque[KnotLineage]] = {}
        # The row ``query_latest_lineage_by_knot_id`` answers with, kept as rows
        # arrive.  Runs are recorded in completion order, which is not always
        # ``finished_at`` order (concurrent runs), so it is a running maximum,
        # not simply the last row.
        self._latest_by_knot: dict[str, KnotLineage] = {}
        self._runs_by_actor: dict[str, deque[RunResult]] = {}
        self._runs_by_parent: dict[str, deque[RunResult]] = {}
        self._knot_sources: dict[str, KnotSourceRecord] = {}
        self._lock = Lock()

    @property
    def retention(self) -> RunRetention:
        """Declare the bounded window this store keeps."""
        return RunRetention(max_runs=self._max_runs)

    async def record_run(self, result: RunResult) -> None:
        """Persist a run result and index its lineage records.

        Evicts the oldest run once the retained count exceeds ``max_runs``.
        What is stored keeps the run's output hashes, not its values; with
        ``round_trip`` on it is ``result`` encoded and parsed back, exactly
        what a persistent backend would return.

        Args:
            result: A ``RunResult`` instance to persist.
        """
        if self._round_trip:
            from pirn.core.run_result import RunResult

            result = RunResult.model_validate_json(RunRecordJson.dumps(result))
        else:
            result = result.model_copy(update={"outputs": result.outputs.hashes_only()})
        with self._lock:
            self._runs[result.run_id] = result
            if result.actor is not None:
                self._runs_by_actor.setdefault(result.actor, deque()).append(result)
            if result.parent_run_id is not None:
                self._runs_by_parent.setdefault(result.parent_run_id, deque()).append(result)
            for rec in result.lineage:
                self._lineage_by_knot.setdefault(rec.knot_id, deque()).append(rec)
                latest = self._latest_by_knot.get(rec.knot_id)
                # Strictly later only: on a tie the earlier-recorded row wins,
                # as ``max`` over the bucket would pick it.
                if latest is None or rec.finished_at > latest.finished_at:
                    self._latest_by_knot[rec.knot_id] = rec
                if rec.output_hash:
                    self._lineage_by_output.setdefault(rec.output_hash, deque()).append(rec)
                for input_hash in rec.parent_input_hashes.values():
                    self._lineage_by_input.setdefault(input_hash, deque()).append(rec)
            self._evict_to_bound()

    def _evict_to_bound(self) -> None:
        """Drop oldest runs until the retained count is within ``max_runs``.

        Caller must hold ``self._lock``.  Every index entry the evicted run
        contributed goes with it — bounding ``_runs`` alone would leave lineage
        growing without limit, which is the thing this exists to prevent.
        """
        while len(self._runs) > self._max_runs:
            # dicts preserve insertion order, so the first key is the oldest run.
            oldest_id = next(iter(self._runs))
            self._purge_indexes(self._runs.pop(oldest_id))

    def _purge_indexes(self, evicted: RunResult) -> None:
        """Remove every index entry contributed by ``evicted``.

        Records are matched by identity, not equality: two runs can produce
        lineage records that compare equal, and dropping a live one would be
        worse than keeping a dead one.
        """
        if evicted.actor is not None:
            self._drop_from(self._runs_by_actor, evicted.actor, evicted)
        if evicted.parent_run_id is not None:
            self._drop_from(self._runs_by_parent, evicted.parent_run_id, evicted)
        for rec in evicted.lineage:
            self._drop_from(self._lineage_by_knot, rec.knot_id, rec)
            if self._latest_by_knot.get(rec.knot_id) is rec:
                # Rare: the newest row of a knot belongs to the oldest run.
                remaining = self._lineage_by_knot.get(rec.knot_id)
                if remaining:
                    self._latest_by_knot[rec.knot_id] = max(
                        remaining, key=lambda row: row.finished_at
                    )
                else:
                    del self._latest_by_knot[rec.knot_id]
            if rec.output_hash:
                self._drop_from(self._lineage_by_output, rec.output_hash, rec)
            for input_hash in rec.parent_input_hashes.values():
                self._drop_from(self._lineage_by_input, input_hash, rec)

    @staticmethod
    def _drop_from(index: dict[str, deque[T]], key: str, item: T) -> None:
        """Remove ``item`` from ``index[key]`` by identity, pruning empty keys.

        The item is the bucket's oldest entry whenever runs are evicted in
        recording order, which is the only way this store evicts, so this is
        O(1).  Any other position is still removed correctly, by a scan.
        """
        bucket = index.get(key)
        if bucket is None:
            return
        if bucket and bucket[0] is item:
            bucket.popleft()
        else:
            for position, entry in enumerate(bucket):
                if entry is item:
                    del bucket[position]
                    break
        if not bucket:
            del index[key]

    async def get_run(self, run_id: str) -> RunResult | None:
        """Fetch a single run by id.

        Args:
            run_id: UUID of the run to retrieve.

        Returns:
            A ``RunResult`` instance, or ``None`` if not found.
        """
        with self._lock:
            return self._runs.get(run_id)

    async def query_lineage_by_output_hash(self, output_hash: str) -> list[KnotLineage]:
        """Return all lineage records whose output matched ``output_hash``.

        Args:
            output_hash: Content hash of the output to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        with self._lock:
            return list(self._lineage_by_output.get(output_hash, []))

    async def query_lineage_by_input_hash(self, input_hash: str) -> list[KnotLineage]:
        """Return all lineage records that consumed ``input_hash`` as an input.

        Args:
            input_hash: Content hash of the input to search for.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        with self._lock:
            return list(self._lineage_by_input.get(input_hash, []))

    async def query_lineage_by_knot_id(self, knot_id: str) -> list[KnotLineage]:
        """Return all lineage records for a specific knot across all runs.

        Args:
            knot_id: Identifier of the knot whose history is requested.

        Returns:
            List of ``KnotLineage`` records, possibly empty.
        """
        with self._lock:
            return list(self._lineage_by_knot.get(knot_id, []))

    async def query_latest_lineage_by_knot_id(self, knot_id: str) -> KnotLineage | None:
        """Return the most recently finished lineage record for ``knot_id``.

        Args:
            knot_id: Identifier of the knot whose latest record is requested.

        Returns:
            The record with the greatest ``finished_at``, or ``None`` if
            ``knot_id`` has never run.
        """
        with self._lock:
            return self._latest_by_knot.get(knot_id)

    async def query_runs_by_actor(self, actor: str) -> list[RunResult]:
        """Return all runs triggered by ``actor``.

        Args:
            actor: Actor string to filter by.

        Returns:
            List of ``RunResult`` objects, possibly empty.
        """
        with self._lock:
            return list(self._runs_by_actor.get(actor, []))

    async def children_of(self, run_id: str) -> list[RunResult]:
        """Return all runs whose ``parent_run_id`` matches ``run_id``.

        Args:
            run_id: UUID of the parent run.

        Returns:
            List of ``RunResult`` objects for all child runs, possibly empty.
        """
        with self._lock:
            return list(self._runs_by_parent.get(run_id, []))

    async def record_knot_source(self, record: KnotSourceRecord) -> None:
        """Persist a knot source snapshot; no-op if the hash already exists.

        Args:
            record: The ``KnotSourceRecord`` to persist.
        """
        with self._lock:
            self._knot_sources.setdefault(record.source_hash, record)

    async def get_knot_source(self, source_hash: str) -> KnotSourceRecord | None:
        """Fetch a knot source snapshot by content hash.

        Args:
            source_hash: SHA-256 hex digest as stored in ``KnotLineage.source_hash``.

        Returns:
            A ``KnotSourceRecord``, or ``None`` if not found.
        """
        with self._lock:
            return self._knot_sources.get(source_hash)
