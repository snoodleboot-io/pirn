"""``RunHeldValues`` — which outputs a run still holds, and when it may let one go."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pirn.engine.shed.shed import Shed


class RunHeldValues:
    """Consumer counts for one run's outputs (PIR-904).

    A run used to hold every value it produced until it ended, so its peak
    memory was the sum of every output.  Now each ``Ok`` output is tracked
    against the children that still have to receive it.  When the last of
    them has (been dispatched with it, or settled without running), the
    engine drops the transport's materialised copy and — if the value is in
    the ``DataStore`` and the knot is not a requested terminal — the value
    itself; lineage keeps the hash, and ``RunResult.outputs`` reads it back
    from the store on demand.

    A value the store does not hold (``RECOMPUTE``, over ``max_value_bytes``)
    is never released: nothing could serve it again.  A knot with no children
    when it completes is never released either — it is a terminal, or a knot
    a mid-run registration may still attach to.

    The same object can be the output of several knots (a knot that returns
    its input).  It is only forgotten by the run's hash cache once no
    unreleased output is that object.
    """

    def __init__(self, shed: Shed, terminals: list[str]) -> None:
        self._shed = shed
        self._terminals = set(terminals)
        self._waiting: dict[str, set[str]] = {}
        self._hashes: dict[str, str] = {}
        self._releasable: set[str] = set()
        self._released: set[str] = set()
        self._owners: dict[int, int] = {}
        self._materialized: dict[str, Any] = {}

    def produced(self, knot_id: str, value: object, content_hash: str, stored: bool) -> None:
        """Record an ``Ok`` output and the children that have yet to receive it."""
        self._hashes[knot_id] = content_hash
        self._owners[id(value)] = self._owners.get(id(value), 0) + 1
        children = set(self._shed.children_by_parent.get(knot_id, ()))
        if children:
            self._waiting[knot_id] = children
            if stored and knot_id not in self._terminals:
                self._releasable.add(knot_id)

    def received(self, child_id: str) -> list[str]:
        """Note that ``child_id`` has its inputs; return parents now fully consumed.

        Every parent returned has had its materialised copy dropped; the
        caller releases those for which :meth:`may_release` is true.
        """
        done: list[str] = []
        for edge in self._shed.parents_of(child_id):
            pending = self._waiting.get(edge.parent_id)
            if pending is None:
                continue
            pending.discard(child_id)
            if not pending:
                del self._waiting[edge.parent_id]
                self._materialized.pop(edge.parent_id, None)
                done.append(edge.parent_id)
        return done

    def may_release(self, knot_id: str) -> bool:
        """Whether ``knot_id``'s value is in the store and not a terminal."""
        return knot_id in self._releasable

    def release(self, knot_id: str, value: object) -> bool:
        """Mark ``knot_id`` released; ``True`` if no other output is ``value``."""
        self._releasable.discard(knot_id)
        self._released.add(knot_id)
        remaining = self._owners.get(id(value), 1) - 1
        if remaining > 0:
            self._owners[id(value)] = remaining
            return False
        self._owners.pop(id(value), None)
        return True

    def is_released(self, knot_id: str) -> bool:
        return knot_id in self._released

    def hash_of(self, knot_id: str) -> str:
        """The content hash recorded for ``knot_id``'s output."""
        return self._hashes[knot_id]

    def materialized(self, parent_id: str) -> tuple[bool, Any]:
        """The parent's value as the transport materialised it, if read already."""
        if parent_id in self._materialized:
            return True, self._materialized[parent_id]
        return False, None

    def remember_materialized(self, parent_id: str, value: object) -> None:
        """Share one materialised copy among a parent's children until all have it."""
        if parent_id in self._waiting:
            self._materialized[parent_id] = value
