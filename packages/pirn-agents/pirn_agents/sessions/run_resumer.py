"""``RunResumer`` — rehydrate a session's current read model from its run chain.

ADR "agents speaks core" WS3 part 2. A session's first turn is run with its
``run_id`` set to the session id (``RunRequest(run_id=session_id)`` via
:meth:`~pirn_agents.sessions.session_chain.SessionChain.run_turn`), so the
session id doubles as the chain's root ``run_id``. Resuming is then a pure
read: walk the chain from that root
(:meth:`~pirn_agents.sessions.session_chain.SessionChain.turns_of`) and
project the current :class:`~pirn_agents.sessions.run_state.RunState` from it.
Each turn's typed values are read from the ``DataStore`` by its lineage
``output_hash``, because the ``outputs`` a history reads back are only an audit
view (PIR-878). Nothing is written, so repeated calls are idempotent and
side-effect-free.
"""

from __future__ import annotations

from typing import Any

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.sessions.resumed_run import ResumedRun
from pirn_agents.sessions.run_state import RunState
from pirn_agents.sessions.session_chain import SessionChain


class RunResumer(Knot):
    """Rehydrate a session's current :class:`RunState` from its run chain."""

    def __init__(
        self,
        *,
        history: Knot | RunHistory,
        data_store: Knot | DataStore,
        session_id: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            history=history,
            data_store=data_store,
            session_id=session_id,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        history: RunHistory,
        data_store: DataStore,
        session_id: str,
        **_: Any,
    ) -> ResumedRun:
        """Return the projected run state for ``session_id`` as a :class:`ResumedRun`.

        Args:
            history: The ``RunHistory`` the session's turns were recorded to.
            data_store: The ``DataStore`` the session's turns were run
                against; each turn's typed values are read from it.
            session_id: The session to rehydrate — the ``run_id`` its first
                turn was run with.

        Returns:
            A :class:`ResumedRun` whose ``data`` is the rehydrated
            :class:`RunState`, or ``None`` (with ``metadata.found`` ``False``)
            when no run exists for ``session_id``.

        Raises:
            TypeError: If ``history`` is not a ``RunHistory``, ``data_store``
                is not a ``DataStore``, or ``session_id`` is not a non-empty
                str.
            TurnValueUnavailableError: If a turn's lineage names a value
                ``data_store`` no longer holds.
        """
        if not isinstance(history, RunHistory):
            raise TypeError(
                f"RunResumer: history must be a RunHistory, got {type(history).__name__}"
            )
        if not isinstance(data_store, DataStore):
            raise TypeError(
                f"RunResumer: data_store must be a DataStore, got {type(data_store).__name__}"
            )
        if not isinstance(session_id, str) or not session_id:
            raise TypeError("RunResumer: session_id must be a non-empty str")
        try:
            turns = await SessionChain.turns_of(history, session_id)
        except KeyError:
            return ResumedRun(session_id=session_id, state=None, turn_count=0)
        state = await RunState.from_chain(session_id=session_id, turns=turns, data_store=data_store)
        return ResumedRun(session_id=session_id, state=state, turn_count=len(turns))
