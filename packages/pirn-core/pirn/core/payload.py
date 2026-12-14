"""``Payload`` — generic base class for all pirn domain payload types.

Every payload carries two things together through the transport layer:

- **metadata** — a typed descriptor (``SignalFrame``, ``LASFile``, etc.)
  that provides provenance, lineage, and structural context.
- **data** — the actual computation result (numpy arrays, fitted models,
  metric dicts, etc.).

Concrete subclasses expose domain-readable aliases for the two slots
(e.g. ``series`` / ``values`` on ``ScadaPayload``) as read-only
properties backed by ``_metadata`` / ``_data``.  Generic code programs
against ``.metadata`` / ``.data``; domain knots use the semantic names.

Hash identity and audit view
----------------------------
A payload has two serialised forms, and they are deliberately different:

- The **audit view**, ``_pirn_audit_dict``, delegates entirely to
  ``metadata._pirn_audit_dict()``.  It is what pydantic emits and what run
  history persists, so it stays small: a gigabyte array never lands in a
  lineage record.  Subclasses may extend it.
- The **hash identity**, ``__pirn_canonical__``, is what
  :class:`~pirn.core.content_hasher.ContentHasher` hashes: the payload type,
  the metadata, and a content digest of ``data``
  (:meth:`~pirn.core.content_hasher.ContentHasher.content_digest`).  Two
  payloads with equal frames and different data therefore hash differently,
  so the engine's ``DataStore`` (keyed by output hash) and replay never serve
  one in place of the other (PIR-884).

Immutability contract
---------------------
A payload is immutable once constructed: neither ``data`` nor anything it
references may be mutated in place.  The data digest is computed on the
first hash and cached on the instance (PIR-886), so a full pass over a large
array happens once, not once per consumer.  Mutating ``data`` afterwards
would leave that cached identity describing bytes the payload no longer
holds — build a new payload instead (the ``derive`` helpers do exactly
this).  The cached digest is not carried by ``copy``, ``deepcopy`` or
``pickle``: a copy recomputes its own on first hash, so a copy that is
mutated before it is hashed never inherits the original's identity.

Transport round-trips use pickle (via ``PickleSerializer`` fallback in
``SerializerRegistry``).  The audit dict is never used for reconstruction.
"""

from __future__ import annotations

from typing import Any, Generic, TypeVar

from pirn.core.content_hasher import ContentHasher
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.exceptions.unhashable_value_error import UnhashableValueError

#: The metadata descriptor: an opaque value that describes itself for the audit trail.
M = TypeVar("M", bound=PirnOpaqueValue)
D = TypeVar("D")


class Payload(PirnOpaqueValue, Generic[M, D]):
    """Base class for all pirn payload types.

    Parameters
    ----------
    metadata:
        Typed metadata descriptor for this payload.
    data:
        The actual data carried by this payload.  Must not be mutated after
        construction (see the module docstring).
    """

    #: Cached content digest of ``data``. Declared on the class as well as set in
    #: ``__init__`` so a payload pickled before the digest existed — read back
    #: from a durable ``DataStore``, a resumed run, or an older worker — still
    #: has the attribute when it is unpickled (its ``__dict__`` lacks the key).
    _data_digest: str | None = None

    def __init__(self, metadata: M, data: D) -> None:
        self._metadata = metadata
        self._data = data
        self._data_digest = None

    @property
    def metadata(self) -> M:
        return self._metadata

    @property
    def data(self) -> D:
        return self._data

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return self._metadata._pirn_audit_dict()

    def __pirn_canonical__(self) -> dict[str, Any]:
        """Hash identity: payload type, metadata, and a content digest of ``data``.

        The metadata is canonicalised exactly as it was before data joined the
        identity, so the frame contributes what it always did.  The data
        contributes :meth:`_content_digest`, computed once per instance.
        """
        return {
            "__payload__": type(self).__qualname__,
            "metadata": self._metadata,
            "data": self._content_digest(),
        }

    def _content_digest(self) -> str:
        """Return the cached content digest of ``data``, computing it on first use.

        Data with no content form at all (a leaf that neither canonicalises
        nor pickles) falls back to this instance's identity token, which no
        other instance shares — a copy included — so such a payload never
        hashes equal to a different one.  That fallback is not cached: the
        token already is per instance.
        """
        digest = self._data_digest
        if digest is None:
            try:
                digest = ContentHasher.content_digest(self._data)
            except UnhashableValueError:
                return f"identity:{self._pirn_identity_token()}"
            self._data_digest = digest
        return digest

    def reset_content_digest(self) -> None:
        """Forget the cached data digest, so the next hash reads ``data`` again.

        The engine calls this on every payload a knot emits: a knot that
        mutates a payload it received and returns it (``p.data[0] = 99; return
        p``) breaks the immutability contract, and its output must still hash
        by what it now holds rather than by the digest cached when it was an
        input. A payload nested inside another value is not reset.
        """
        self._data_digest = None

    def __getstate__(self) -> dict[str, Any]:
        """Drop the cached digest from copies and pickles (see the module docstring)."""
        state = dict(self.__dict__)
        state["_data_digest"] = None
        return state

    def __repr__(self) -> str:
        return f"{type(self).__name__}(metadata={self._metadata!r})"
