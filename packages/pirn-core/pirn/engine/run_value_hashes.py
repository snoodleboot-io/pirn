"""``RunValueHashes`` — each value's content hash, computed once per run.

The engine needs a value's content hash in several places: as the knot's
output hash, as its ``DataStore`` key, in its lineage row, and again as an input
hash of every child that consumes it (and of every child that skips because of
it).  Before PIR-886 each of those sites called
:meth:`~pirn.core.content_hasher.ContentHasher.hash` afresh, so a value with
``k`` children was hashed ``k + 2`` times — and since PIR-884 a ``Payload``
hash covers its data, so each of those is a full pass over a possibly large
array.

One instance lives for exactly one run.  It is keyed by object identity, and it
holds a strong reference to every value it has hashed: while the run is alive
none of those values can be freed, so CPython cannot hand its address to a new
object and an ``id()`` can never be mistaken for a different value (the
address-reuse hazard of PIR-852).  The values it holds are the run's own
results, which the engine keeps for the whole run anyway, so the cache costs no
extra retention.
"""

from __future__ import annotations

from typing import Any, TypeGuard

from pirn.core.content_hasher import ContentHasher
from pirn.core.ok import Ok


class RunValueHashes:
    """Identity-keyed, run-scoped cache of :meth:`ContentHasher.hash` results."""

    def __init__(self) -> None:
        self._by_identity: dict[int, tuple[object, str]] = {}

    def hash(self, value: object) -> str:
        """Return ``ContentHasher.hash(value)``, computing it at most once per run.

        An ``Ok`` (the input a ``RECEIVE_ERRORS`` child receives) is hashed from
        its wrapped value's cached hash, exactly as :meth:`Ok.__pirn_canonical__
        <pirn.core.ok.Ok.__pirn_canonical__>` defines it, so the value inside is
        not hashed a second time.

        Args:
            value: Any value the run produced or consumed.

        Returns:
            The value's ``sha256:`` content hash.
        """
        entry = self._by_identity.get(id(value))
        if entry is not None and entry[0] is value:
            return entry[1]
        if RunValueHashes._is_ok(value):
            digest = ContentHasher.hash(Ok.canonical_for(self.hash(value.value)))
        else:
            digest = ContentHasher.hash(value)
        self._by_identity[id(value)] = (value, digest)
        return digest

    @staticmethod
    def _is_ok(value: object) -> TypeGuard[Ok[Any]]:
        """Narrow to ``Ok[Any]``: an ``Ok`` here may wrap any value."""
        return isinstance(value, Ok)

    def hash_inputs(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Hash every input of a knot, keyed by input name."""
        return {name: self.hash(value) for name, value in inputs.items()}
