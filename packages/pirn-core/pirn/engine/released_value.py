"""``ReleasedValue`` — what a run keeps of an output it has let go of."""

from __future__ import annotations


class ReleasedValue:
    """Stands in, in the engine's result map, for a value the run released.

    Once every child of a knot has received its output and the output is in
    the run's ``DataStore``, the engine drops the value from memory and puts
    this in its place (PIR-904): the knot id and the content hash — exactly
    what lineage records.  ``RunValueHashes`` answers its hash without the
    value, and a knot registered mid-run that consumes it has the value read
    back from the store before dispatch.  It never reaches a knot or a
    ``RunResult``.
    """

    __slots__ = ("_content_hash", "_knot_id")

    def __init__(self, knot_id: str, content_hash: str) -> None:
        self._knot_id = knot_id
        self._content_hash = content_hash

    @property
    def knot_id(self) -> str:
        return self._knot_id

    @property
    def content_hash(self) -> str:
        return self._content_hash

    def __repr__(self) -> str:
        return f"ReleasedValue({self._knot_id!r}, {self._content_hash!r})"
