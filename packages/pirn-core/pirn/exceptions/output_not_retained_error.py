"""Raised when ``RunResult.outputs`` cannot produce a knot's value any more."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class OutputNotRetainedError(PirnError, LookupError):
    """A knot's output is known by hash, but nothing that holds it is reachable.

    ``RunResult.outputs`` holds a run's terminal values and reads every other
    ``Ok`` output from the run's ``DataStore`` by content hash when it is looked
    up (PIR-904).  That read can fail: a bounded store evicted the value, it
    was scrubbed, it was never stored (``ValueRetentionMode.RECOMPUTE``, or
    over the store's ``max_value_bytes``), or the ``RunResult`` was read back
    from a history with no data store attached.  This error says which knot
    and which hash, so the caller can recompute or fetch it elsewhere.

    It is deliberately **not** a ``KeyError``: ``Mapping.get`` swallows
    ``KeyError``, and a lost value must never read back as the ``get``
    default.  The knot *did* produce an output; ``knot_id in outputs`` stays
    true.

    Attributes:
        knot_id: The knot whose output was asked for.
        content_hash: Its lineage ``output_hash``, or ``None`` if the output
            was recorded without one.
    """

    def __init__(self, *, knot_id: str, content_hash: str | None, reason: str) -> None:
        """Describe the miss.

        Args:
            knot_id: The knot whose output was asked for.
            content_hash: The output's content hash, if known.
            reason: Why it cannot be produced.
        """
        message = (
            f"the output of knot {knot_id!r} (output_hash {content_hash!r}) is not "
            f"available: {reason}"
        )
        super().__init__(message)
        self._knot_id = knot_id
        self._content_hash = content_hash

    @property
    def knot_id(self) -> str:
        return self._knot_id

    @property
    def content_hash(self) -> str | None:
        return self._content_hash
