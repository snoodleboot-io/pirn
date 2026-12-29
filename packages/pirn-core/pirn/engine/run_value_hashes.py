"""``RunValueHashes`` — each value's content hash, computed once per emission.

The engine needs a value's content hash in several places: as the knot's
output hash, as its ``DataStore`` key, in its lineage row, and again as an input
hash of every child that consumes it (and of every child that skips because of
it).  Before PIR-886 each of those sites called
:meth:`~pirn.core.content_hasher.ContentHasher.hash` afresh, so a value with
``k`` children was hashed ``k + 2`` times — and since PIR-884 a ``Payload``
hash covers its data, so each of those is a full pass over a possibly large
array.

Outputs are always hashed fresh (:meth:`RunValueHashes.hash_output`); only the
*consumers* of a value — the lineage row, the children's input hashes — read the
cache.  A knot may mutate an input it received and return it (the common pandas
idiom), so the object it emits is not the value it was given even though its
``id()`` is the same: reusing the input's hash would key the mutated value under
its parent's hash.  Each emission therefore costs one hash, including a knot
that returns its input unchanged.

One instance lives for exactly one run.  It is keyed by object identity, and it
holds a strong reference to every value it has hashed: while the run is alive
none of those values can be freed, so CPython cannot hand its address to a new
object and an ``id()`` can never be mistaken for a different value (the
address-reuse hazard of PIR-852).  The values it holds are the run's own
results; when the engine releases an output (PIR-904) it calls :meth:`forget`
so the cache does not keep the value alive, and the dropped entry can no longer
be matched by a new object at the same address.  A released output's hash is
answered from its :class:`~pirn.engine.released_value.ReleasedValue`.

A value :meth:`ContentHasher.hash` cannot canonicalise gets the shared
``sha256:unhashable:<type>`` sentinel there.  The engine never keys a value by
it — two such outputs would share one ``DataStore`` entry — and falls back to
:meth:`ContentHasher.content_digest`, then to a token unique to this value.
"""

from __future__ import annotations

import uuid
from typing import Any, TypeGuard

from pirn.core.content_hasher import ContentHasher
from pirn.core.ok import Ok
from pirn.core.payload import Payload
from pirn.core.unhashable_error import UnhashableError
from pirn.engine.released_value import ReleasedValue
from pirn.exceptions.unhashable_value_error import UnhashableValueError


class RunValueHashes:
    """Identity-keyed, run-scoped cache of content hashes."""

    def __init__(self) -> None:
        self._by_identity: dict[int, tuple[object, str]] = {}

    def hash(self, value: object) -> str:
        """Return ``value``'s content hash, reusing the one already taken this run.

        For consumers of a value: its lineage row and the input hashes of the
        knots that read it.  An ``Ok`` (the input a ``RECEIVE_ERRORS`` child
        receives) is hashed from its wrapped value's cached hash, exactly as
        :meth:`Ok.__pirn_canonical__ <pirn.core.ok.Ok.__pirn_canonical__>`
        defines it, so the value inside is not hashed a second time.

        Args:
            value: Any value the run produced or consumed.

        Returns:
            The value's ``sha256:`` content hash.
        """
        entry = self._by_identity.get(id(value))
        if entry is not None and entry[0] is value:
            return entry[1]
        if isinstance(value, ReleasedValue):
            return value.content_hash
        return self._remember(value, self._compute(value))

    def hash_output(self, value: object) -> str:
        """Hash a value a knot just emitted, fresh, and make it the cached hash.

        Never reads the cache: the object may be an input the knot mutated
        before returning it.  A ``Payload``'s cached data digest is reset for
        the same reason.

        Args:
            value: The value inside the knot's ``Ok``.

        Returns:
            The value's ``sha256:`` content hash.
        """
        if RunValueHashes._is_payload(value):
            value.reset_content_digest()
        return self._remember(value, self._compute(value))

    def hash_inputs(self, inputs: dict[str, Any]) -> dict[str, str]:
        """Hash every input of a knot, keyed by input name."""
        return {name: self.hash(value) for name, value in inputs.items()}

    def forget(self, value: object) -> None:
        """Drop the cached hash of exactly ``value``, releasing the reference to it."""
        entry = self._by_identity.get(id(value))
        if entry is not None and entry[0] is value:
            del self._by_identity[id(value)]

    def _remember(self, value: object, digest: str) -> str:
        self._by_identity[id(value)] = (value, digest)
        return digest

    def _compute(self, value: object) -> str:
        if RunValueHashes._is_ok(value):
            return ContentHasher.hash(Ok.canonical_for(self.hash(value.value)))
        digest = ContentHasher.hash(value)
        if not digest.startswith(f"sha256:{UnhashableError.sentinel}:"):
            return digest
        try:
            return ContentHasher.content_digest(value)
        except UnhashableValueError:
            # Unique to this value for the run; a replay against it refuses
            # rather than serving another value under a shared key.
            return f"sha256:identity:{uuid.uuid4().hex}"

    @staticmethod
    def is_reproducible(digest: str) -> bool:
        """True if *digest* would be computed again for an equal value.

        False only for the per-value identity token minted for a value with no
        content hash at all: recomputing that value can never reproduce its
        hash, so the engine stores it even when its knot asks to recompute
        (PIR-885).
        """
        return not digest.startswith("sha256:identity:")

    @staticmethod
    def _is_payload(value: object) -> TypeGuard[Payload[Any, Any]]:
        """Narrow to ``Payload[Any, Any]``: any payload type may be emitted."""
        return isinstance(value, Payload)

    @staticmethod
    def _is_ok(value: object) -> TypeGuard[Ok[Any]]:
        """Narrow to ``Ok[Any]``: an ``Ok`` here may wrap any value."""
        return isinstance(value, Ok)
