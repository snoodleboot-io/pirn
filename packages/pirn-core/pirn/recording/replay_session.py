"""``ReplaySession`` — a recorded run, indexed so the engine can serve from it."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pirn.core.err import Err
from pirn.core.knot_lineage import KnotLineage
from pirn.core.ok import Ok
from pirn.core.result import Result
from pirn.core.skipped import Skipped
from pirn.engine.run_value_hashes import RunValueHashes
from pirn.managers.exception_record import ExceptionRecord
from pirn.recording.invocation_identity import InvocationIdentity
from pirn.recording.replay_mismatch_error import ReplayMismatchError
from pirn.recording.replay_recompute import ReplayRecompute
from pirn.recording.replay_value_unavailable_error import ReplayValueUnavailableError

if TYPE_CHECKING:
    from pirn.backends.base.data_store import DataStore
    from pirn.backends.base.run_history import RunHistory
    from pirn.core.knot import Knot
    from pirn.core.run_result import RunResult


class ReplaySession:
    """A past run, indexed by knot id, that a new run can be served from.

    Pass one to ``Tapestry.run(request, replay=session)`` to put that run in
    replay posture: each knot's recorded outcome is resolved from this
    session's lineage and the tapestry's ``DataStore`` instead of being
    executed.  A knot with a side effect — a network call, a counter, a write
    — does not run at all.

    There is no matching *record* posture because core already records
    unconditionally: every run writes a ``KnotLineage`` row per knot and puts
    every ``Ok`` value into the ``DataStore`` under its content hash — except
    the values it is told not to keep, below.  The
    three-way record/replay/passthrough posture that hand-rolled cassettes
    need collapses, in core, to "replay or not".  What is not automatic is
    *durability*: the default ``InMemoryDataStore`` discards the recording
    with the process, and evicts within it once its declared ``retention``
    ceiling is reached (PIR-839), so a recording meant to outlive the run —
    or a long run whose early values must stay replayable — needs a durable
    ``data_store=`` on the ``Tapestry``.

    Identity and matching
    ---------------------
    Within a run, ``knot_id`` is unique — the engine dispatches each knot in
    the shed exactly once and writes exactly one lineage row for it, including
    for knots that fan out over a ``Map``/``ZipMap``/``DictMap`` input (the
    per-element calls happen *inside* one invocation, whose single output is
    the whole list).  ``knot_id`` is therefore the index, and the hashes
    ``KnotLineage`` records are the *guard*: a row is honoured only if its
    ``knot_config_hash``, ``parent_input_hashes`` and recorded
    ``config_values_hash`` all agree with what this run is about to feed the
    knot.  Anything else raises ``ReplayMismatchError``.

    ``Parameter`` knots are the deliberate exception: they always execute.
    Their value comes from the ``RunRequest``, not from a parent, and
    ``KnotConfig`` does not carry it — a parameter bound to ``1`` and one
    bound to ``99`` record byte-identical config hashes and identically empty
    input hashes.  Replaying them by substitution would silently ignore the
    parameters the caller just supplied.  Instead they are bound and run as
    usual and their output hash is checked against the recording, so a
    changed parameter fails loudly at the parameter itself rather than
    corrupting everything downstream of it.

    Values the recording did not store
    ----------------------------------
    A knot configured ``ValueRetentionMode.RECOMPUTE``, or whose value its
    store declined as larger than ``max_value_bytes``, records its output hash
    with ``value_stored=False`` and no value (PIR-885).  When such a value is
    not in the ``DataStore`` at replay time, :meth:`resolve` answers
    ``ReplayRecompute`` and the engine re-executes the knot on its replayed
    inputs; :meth:`verify_recomputed` then serves the new output only if it
    hashes to the recorded ``output_hash``.  A different hash means the knot
    is nondeterministic and raises ``ReplayMismatchError`` — recomputing is
    sound only for a knot that gives the same output for the same inputs, and
    the hash check is what enforces it.  A value that *was* stored and is now
    gone is never recomputed: the knot was not declared safe to re-run, so
    that still raises ``ReplayValueUnavailableError``.

    Attributes:
        source_run_id: The ``run_id`` this session serves from.
    """

    def __init__(self, *, source_run: RunResult, allow_new_knots: bool = False) -> None:
        """Index a ``RunResult`` for replay.

        Prefer :meth:`from_history`, which loads the run for you.

        Args:
            source_run: The completed run to serve recorded outcomes from.
            allow_new_knots: When ``False`` (the default — unchanged from
                before this parameter existed), every non-``Parameter`` knot
                the run dispatches must have a matching recorded row, or the
                engine raises ``ReplayMismatchError``: a recording that
                cannot be honoured never falls back to live execution. Pass
                ``True`` to relax that for knots this recording has no row
                for at all (as opposed to one with a *different* recorded
                config or inputs, which still raises either way) — those run
                live instead of raising. This is for extending a prior run
                with new terminals that were not part of it, e.g. resuming a
                suspended HITL run past an approval gate: the knots up to and
                including the gate replay from the recording, and whatever
                comes after — genuinely new to this continuation — executes
                for the first time. See ``Engine._invoke``.
        """
        self._source_run_id: str = source_run.run_id
        self._rows: dict[str, KnotLineage] = {row.knot_id: row for row in source_run.lineage}
        self._exceptions: dict[str, ExceptionRecord] = {
            record.id: record for record in source_run.exceptions
        }
        self._allow_new_knots = bool(allow_new_knots)

    @classmethod
    async def from_history(
        cls, *, history: RunHistory, run_id: str, allow_new_knots: bool = False
    ) -> ReplaySession:
        """Load a recorded run from *history* and index it for replay.

        Args:
            history: The ``RunHistory`` the original run was recorded to.
            run_id: The run to replay.
            allow_new_knots: See :meth:`__init__`.

        Returns:
            A ``ReplaySession`` over that run.

        Raises:
            KeyError: If *run_id* is not present in *history*.
        """
        source_run: RunResult | None = await history.get_run(run_id)
        if source_run is None:
            raise KeyError(f"run {run_id!r} not found in history; cannot replay it")
        return cls(source_run=source_run, allow_new_knots=allow_new_knots)

    @property
    def source_run_id(self) -> str:
        return self._source_run_id

    @property
    def allow_new_knots(self) -> bool:
        """Whether a knot with no recorded row runs live instead of raising."""
        return self._allow_new_knots

    def row_for(self, knot_id: str) -> KnotLineage | None:
        """Return the recorded lineage row for *knot_id*, or ``None``."""
        return self._rows.get(knot_id)

    def verify_executed(self, *, knot_id: str, output_hash: str) -> None:
        """Check a knot that replay executed anyway against the recording.

        Used for ``Parameter`` knots, which replay binds and runs rather than
        substitutes.

        Args:
            knot_id: The knot that executed.
            output_hash: Content hash of the value it produced.

        Raises:
            ReplayMismatchError: If the recording has no row for *knot_id*, or
                records a different output hash.
        """
        row = self._require_row(knot_id)
        if row.output_hash != output_hash:
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    f"the recorded run produced output hash {row.output_hash!r} here "
                    f"but this run produced {output_hash!r} — the supplied value "
                    "differs from the one that was recorded"
                ),
            )

    def verify_recomputed(
        self, *, knot_id: str, result: Result[Any], output_hash: str | None
    ) -> None:
        """Check a knot replay re-executed because its value was not stored.

        Args:
            knot_id: The knot that :meth:`resolve` answered ``ReplayRecompute``
                for and the engine re-executed.
            result: What the re-execution produced.
            output_hash: Content hash of ``result``'s value when it is ``Ok``,
                else ``None``.

        Raises:
            ReplayMismatchError: If the re-execution did not succeed, or its
                output hashes differently from the recording — the knot is
                nondeterministic and its value cannot be recomputed.
        """
        row = self._require_row(knot_id)
        recorded = row.output_hash
        remedy = (
            "Recomputing a value is only sound for a deterministic knot; keep this "
            "knot's value instead (`KnotConfig(value_retention=ValueRetentionMode.STORE)`, "
            "and a DataStore whose max_value_bytes admits it)."
        )
        if not isinstance(result, Ok):
            outcome = "failed" if isinstance(result, Err) else "was skipped"
            detail = (
                f": {result.record.exc_type}: {result.record.message}"
                if isinstance(result, Err)
                else ""
            )
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    "the recording did not store this knot's value, so replay re-executed "
                    f"it to recompute output hash {recorded!r}, but the re-execution "
                    f"{outcome}{detail}"
                ),
                remedy=remedy,
            )
        if recorded is not None and not RunValueHashes.is_reproducible(recorded):
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    "the recording did not store this knot's value, and its recorded output "
                    f"hash {recorded!r} is an identity token rather than a content hash — the "
                    "value has no canonical form, so a recomputed value cannot be verified"
                ),
                remedy=(
                    "Give the output type a `__pirn_canonical__`, or use a DataStore whose "
                    "max_value_bytes admits the value."
                ),
            )
        if output_hash != recorded:
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    "the recording did not store this knot's value, so replay re-executed "
                    f"it on its replayed inputs, and it produced output hash {output_hash!r} "
                    f"where the recording has {recorded!r} — knot {knot_id!r} is "
                    "nondeterministic: the same inputs gave a different output"
                ),
                remedy=remedy,
            )

    async def resolve(
        self,
        *,
        knot: Knot,
        knot_config_hash: str,
        parent_input_hashes: dict[str, str],
        data_store: DataStore,
    ) -> Result[Any] | ReplayRecompute:
        """Return the recorded outcome for *knot* without executing it.

        Args:
            knot: The knot this run was about to dispatch.
            knot_config_hash: Hash of the knot's config, as the engine
                computes it for the lineage row.
            parent_input_hashes: Content hashes of the values this run
                resolved for the knot's parents.
            data_store: Where the recorded value is read from.

        Returns:
            ``Ok`` carrying the recorded value, ``Skipped`` carrying the
            recorded reason, or ``Err`` carrying a rebindable copy of the
            recorded exception — or ``ReplayRecompute`` when the recording
            deliberately did not store the value and the store does not have
            it, telling the engine to re-execute the knot and pass the result
            to :meth:`verify_recomputed`.

        Raises:
            ReplayMismatchError: If the recording does not describe this
                invocation.
            ReplayValueUnavailableError: If it does, but the value is no
                longer in *data_store* — scrubbed past its TTL, or evicted by
                a store whose ``retention`` declares a ceiling — and the row
                does not mark it as recomputable.
        """
        knot_id = knot.knot_id
        row = self._require_row(knot_id)
        self._require_match(row=row, knot=knot, knot_config_hash=knot_config_hash)
        self._require_inputs_match(row=row, parent_input_hashes=parent_input_hashes)

        if row.outcome == "skipped":
            return Skipped(
                reason=row.skip_reason or "replayed_skip",
                propagates=row.extra.get("skip_propagates") is True,
            )
        if row.outcome == "err":
            return Err(record=self._replayed_exception(row))

        output_hash = row.output_hash
        if output_hash is None:
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    f"the recorded row has outcome {row.outcome!r} but no output hash, "
                    "so there is nothing to serve"
                ),
            )
        # Read straight through rather than probing with `has()` first.  A
        # bounded store evicts on other knots' writes (PIR-839), so a
        # has-then-get pair has a real window in which the value disappears
        # between the two calls and the `get` raises a bare `KeyError` past
        # this method's documented contract.  Reading once closes the window,
        # and the store's own `KeyError` message is the best account of *why*
        # the value is gone — an evicted value says so, where `has()` returning
        # `False` cannot tell eviction from a hash that was never written.
        # Only `KeyError` is caught: a `DataIntegrityError` from a store whose
        # bytes failed their signature check is a different failure and must
        # not be laundered into "the value is missing".
        try:
            value = await data_store.get(output_hash)
        except KeyError as absent:
            if not row.value_stored:
                # Never stored on purpose (PIR-885): rebuild it from the
                # replayed inputs and verify it, rather than report it gone.
                return ReplayRecompute(knot_id=knot_id, output_hash=output_hash)
            raise ReplayValueUnavailableError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                output_hash=output_hash,
                detail=str(absent) if str(absent) != repr(output_hash) else None,
            ) from absent
        return Ok(value=value)

    # ------------------------------------------------------------- internals

    def _require_row(self, knot_id: str) -> KnotLineage:
        row = self._rows.get(knot_id)
        if row is None:
            raise ReplayMismatchError(
                knot_id=knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    "the recorded run has no lineage row for this knot — it was "
                    "added to the tapestry after the recording, or the recording "
                    "ran a different set of terminals"
                ),
            )
        return row

    def _require_match(self, *, row: KnotLineage, knot: Knot, knot_config_hash: str) -> None:
        if row.knot_config_hash != knot_config_hash:
            raise ReplayMismatchError(
                knot_id=knot.knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    f"knot config hash changed since the recording "
                    f"({row.knot_config_hash!r} -> {knot_config_hash!r})"
                ),
            )
        recorded_literals = row.config_values_hash
        current_literals = InvocationIdentity.config_values_hash(knot)
        if recorded_literals != current_literals:
            raise ReplayMismatchError(
                knot_id=knot.knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    f"the knot's literal constructor arguments changed since the "
                    f"recording ({recorded_literals!r} -> {current_literals!r})"
                ),
            )
        # Equality is not enough. A literal with no canonical form hashes to
        # ``sha256:unhashable:<Type>``, which every instance of that type
        # shares — so two knots holding *different* objects compare equal here
        # and a stale recorded output would be served with no signal (PIR-836).
        # Refuse instead, consistent with the rest of this class: replay fails
        # loudly rather than substituting a value it cannot vouch for.
        if not InvocationIdentity.is_comparable(current_literals):
            raise ReplayMismatchError(
                knot_id=knot.knot_id,
                source_run_id=self._source_run_id,
                reason=(
                    f"the knot has a literal constructor argument with no canonical "
                    f"content hash ({current_literals!r}), so the recording cannot be "
                    f"shown to describe this invocation — every instance of that type "
                    f"hashes alike. Pass the value from a parent knot, give its type a "
                    f"`__pirn_canonical__`, or run without replay"
                ),
            )

    def _require_inputs_match(
        self,
        *,
        row: KnotLineage,
        parent_input_hashes: dict[str, str],
    ) -> None:
        if row.parent_input_hashes == parent_input_hashes:
            return
        raise ReplayMismatchError(
            knot_id=row.knot_id,
            source_run_id=self._source_run_id,
            reason=(
                f"parent input hashes differ from the recording "
                f"(recorded {row.parent_input_hashes!r}, this run {parent_input_hashes!r})"
            ),
        )

    def _replayed_exception(self, row: KnotLineage) -> ExceptionRecord:
        """Rebuild the recorded failure as an unbound placeholder record.

        The engine re-registers it with this run's ``ExceptionManager``, so the
        replayed run reports the same failure under its own run id.
        """
        recorded = self._exceptions.get(row.error_record_id or "")
        if recorded is None:
            return ExceptionRecord(
                run_id="<unbound>",
                knot_id=row.knot_id,
                exc_type="ReplayedError",
                message=(
                    f"knot {row.knot_id!r} failed in recorded run "
                    f"{self._source_run_id!r}; the exception record was not retained"
                ),
                traceback_text="",
            )
        return ExceptionRecord(
            run_id="<unbound>",
            knot_id=row.knot_id,
            exc_type=recorded.exc_type,
            message=recorded.message,
            traceback_text=recorded.traceback_text,
        )
