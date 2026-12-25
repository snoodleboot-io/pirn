"""``ReplayRecompute`` — replay's answer for a value the recording chose not to store."""

from __future__ import annotations


class ReplayRecompute:
    """The recorded value was never stored; re-execute the knot and verify it.

    Returned by :meth:`ReplaySession.resolve
    <pirn.recording.replay_session.ReplaySession.resolve>` in place of a
    ``Result`` when the recording's row matches this invocation, its outcome
    was ``ok``, its value is not in the ``DataStore``, and the row is marked
    ``value_stored=False`` — the knot was ``ValueRetentionMode.RECOMPUTE``, or
    the store declined the value as oversize (PIR-885).

    The engine dispatches the knot on its replayed inputs and hands the result
    to :meth:`ReplaySession.verify_recomputed
    <pirn.recording.replay_session.ReplaySession.verify_recomputed>`, which
    accepts it only if it hashes to :attr:`output_hash`.

    Attributes:
        knot_id: The knot to re-execute.
        output_hash: The content hash the recording says it produced.
    """

    def __init__(self, *, knot_id: str, output_hash: str) -> None:
        self._knot_id = knot_id
        self._output_hash = output_hash

    @property
    def knot_id(self) -> str:
        return self._knot_id

    @property
    def output_hash(self) -> str:
        return self._output_hash
