"""``TurnValueUnavailableError`` — a session turn's recorded value is gone from the store."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class TurnValueUnavailableError(PirnError, LookupError):
    """A turn's lineage names an output the ``DataStore`` no longer holds.

    :meth:`~pirn_agents.sessions.run_state.RunState.from_chain` rebuilds a
    session's messages, tool results and plan from the typed values each turn
    produced. Those values live in the ``DataStore`` under the hash the turn's
    lineage row records; the ``RunResult.outputs`` a history reads back holds
    only their hashes (PIR-878, PIR-904). When the hash is recorded but the value is
    absent — scrubbed past a TTL, evicted by a bounded store, or this is a
    different store from the one the turns wrote to — the projection cannot be
    built faithfully, and dropping the turn's contribution would hand back a
    session that silently lost history. So it raises this instead.

    Subclasses ``LookupError`` as well, so an ``except LookupError`` handler
    catches it.

    Attributes:
        session_id: The session being projected.
        run_id: The turn whose value is missing.
        knot_id: The output key (knot id) whose value is missing.
        output_hash: The content hash the lineage row records.
        detail: What the store said about the absence, when it said anything.
    """

    def __init__(
        self,
        *,
        session_id: str,
        run_id: str,
        knot_id: str,
        output_hash: str,
        detail: str | None = None,
    ) -> None:
        """Report a turn value that the data store can no longer produce.

        Args:
            session_id: The session being projected.
            run_id: The turn whose value is missing.
            knot_id: The output key (knot id) whose value is missing.
            output_hash: The content hash the lineage row records.
            detail: The store's own account of the absence, when it gave one.
        """
        cause = (
            detail
            if detail is not None
            else (
                "The value was scrubbed past its TTL, evicted by a bounded store, or "
                "this is not the DataStore the session's turns were run against."
            )
        )
        super().__init__(
            f"session {session_id!r}: turn {run_id!r} recorded output {knot_id!r} under "
            f"hash {output_hash!r}, but no value is stored under it. {cause}"
        )
        self._session_id = session_id
        self._run_id = run_id
        self._knot_id = knot_id
        self._output_hash = output_hash
        self._detail = detail

    @property
    def session_id(self) -> str:
        return self._session_id

    @property
    def run_id(self) -> str:
        return self._run_id

    @property
    def knot_id(self) -> str:
        return self._knot_id

    @property
    def output_hash(self) -> str:
        return self._output_hash

    @property
    def detail(self) -> str | None:
        return self._detail
