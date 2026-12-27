"""What must agree for two knot invocations to be the same computation."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, ClassVar

from pirn.core.content_hasher import ContentHasher
from pirn.core.identity_weak_memo import IdentityWeakMemo

if TYPE_CHECKING:
    from pirn.core.knot import Knot
    from pirn.core.knot_config import KnotConfig


class InvocationIdentity:
    """Hashes the part of a knot's inputs that lineage does not already cover.

    ``KnotLineage`` records ``knot_config_hash`` and ``parent_input_hashes``,
    which between them describe a knot's framework configuration and every
    value that reached it from a parent.  They do **not** describe the literal
    arguments passed to the knot's constructor — ``Scale(x=parent, factor=3)``
    keeps ``factor`` in ``Knot.config_values``, and it reaches ``process()``
    as an input without ever being hashed.

    Two such knots therefore record identical ``knot_config_hash``, identical
    ``parent_input_hashes`` and identical ``source_hash`` while computing
    different answers.  That is harmless for a re-executing helper like
    ``pirn.knot_diff.KnotDiff.replay_run`` — the knot runs, so the literal is honoured —
    but it is fatal for a replay that *substitutes* the recorded output: the
    stale value would be served with no signal that anything had changed.

    This class closes that hole by hashing ``config_values`` into the lineage
    row's ``config_values_hash`` field, so replay can compare it.  It is
    deliberately not folded into ``knot_config_hash``: that hash is a published
    cross-run join key and changing what it covers would invalidate every
    stored history (PIR-836).

    Not every literal is comparable, and the failure is not symmetric:

    * plain values (``int``, ``str``, ``dict``, ...) get a true content hash;
    * a :class:`~pirn.core.pirn_opaque_value.PirnOpaqueValue` — an LLM
      provider, a tool, a connection pool — is *identity-keyed*, so the same
      logical object hashes differently in another process.  That produces a
      false *mismatch*, which is safe: replay raises
      :class:`~pirn.recording.replay_mismatch_error.ReplayMismatchError`.  It
      never falls back to running the knot live.  The identity token is unique
      per instance even when CPython reuses a freed object's address (PIR-852).
      This covers a :class:`~pirn.connectors.connector_base.ConnectorBase`
      (HTTP LLM and embedding providers, HTTP, MCP and SQL connectors) too,
      whose ``__pirn_canonical__`` returns the identity token rather than its
      per-class audit form (PIR-848).  A type that defines its own
      ``__pirn_canonical__`` gets a true content hash instead; a
      :class:`~pirn.core.declarable_resource.DeclarableResource` (every
      connector, and the agents package's stores, backends, clients, sandboxes
      and providers) gets one once the operator declares its identity, and
      replays across processes under it (PIR-851).  The same holds for such a
      value inside a pydantic model literal (PIR-853);
    * a fully opaque object with no pydantic schema, alone or inside a model
      literal, canonicalises to
      ``sha256:unhashable:<Type>``, which is **equal for two different
      instances**.  That produces a false *match*, which is not safe: a
      recorded output would be served for a knot configured with a different
      object.

    :meth:`is_comparable` exists so callers can refuse the third case rather
    than trusting an equality that does not mean what it looks like.
    """

    #: Marker ``ContentHasher.hash`` emits when a value has no canonical form.  Every
    #: instance of such a type shares it, so it can never establish identity.
    uncomparable_marker: ClassVar[str] = ":unhashable:"

    # The last ``config_values_hash`` computed for a knot, per live ``KnotConfig``
    # (the object every run-scoped copy of the knot shares), with the literal
    # items it was computed from.  The engine asks for this hash for every knot
    # on every run (PIR-904).  An entry is served only when the knot's literals
    # are the *same objects* it was computed from, and only literals whose
    # canonical form cannot change are remembered at all: a list could be
    # mutated in place, and a ``DeclarableResource`` hashes differently once its
    # identity is declared, so those are hashed afresh every time.
    _values_hashes: ClassVar[
        IdentityWeakMemo[KnotConfig, tuple[tuple[tuple[str, Any], ...], str]]
    ] = IdentityWeakMemo()

    # Exact types whose canonical form is fixed by the value alone.  Exact, not
    # ``isinstance``: a ``str`` or ``int`` subclass may carry its own
    # ``__pirn_canonical__`` or identity token.
    _immutable_leaf_types: ClassVar[frozenset[type]] = frozenset(
        {type(None), bool, int, float, str, bytes}
    )

    @staticmethod
    def config_values_hash(knot: Knot) -> str | None:
        """Return a content hash of ``knot``'s literal constructor arguments.

        Returns ``None`` when the knot has none, so the common case adds
        nothing to the lineage row and ``None == None`` is a valid match.

        Args:
            knot: The knot whose literal (non-parent) inputs to hash.

        Returns:
            A ``sha256:``-prefixed hex digest, or ``None`` if there are no
            literal inputs.  The digest may be an ``unhashable`` marker — see
            :meth:`is_comparable` before treating equality as identity.
        """
        values = dict(knot.config_values)
        if not values:
            return None
        items = tuple(values.items())
        config = knot.config
        cached = InvocationIdentity._values_hashes.get(config)
        if cached is not None and InvocationIdentity._same_objects(cached[0], items):
            return cached[1]
        digest = ContentHasher.hash(values)
        if all(InvocationIdentity._is_immutable(value) for _, value in items):
            InvocationIdentity._values_hashes.put(config, (items, digest))
        return digest

    @staticmethod
    def _same_objects(
        remembered: tuple[tuple[str, Any], ...], current: tuple[tuple[str, Any], ...]
    ) -> bool:
        """Whether *current* holds exactly the names and value objects of *remembered*."""
        if len(remembered) != len(current):
            return False
        return all(
            old_name == new_name and old_value is new_value
            for (old_name, old_value), (new_name, new_value) in zip(
                remembered, current, strict=True
            )
        )

    @classmethod
    def _is_immutable(cls, value: Any) -> bool:
        """Whether *value*'s canonical form is fixed for the life of the object."""
        if type(value) in cls._immutable_leaf_types:
            return True
        if type(value) is tuple:
            return all(cls._is_immutable(item) for item in value)  # pyright: ignore[reportUnknownVariableType]  # an exact tuple's items are untyped by construction
        return False

    @classmethod
    def is_comparable(cls, config_values_hash: str | None) -> bool:
        """Whether equality of ``config_values_hash`` establishes identity.

        ``None`` (no literals) is comparable: two knots without literals
        genuinely agree.  A digest is comparable.  An ``unhashable`` marker is
        not — it is shared by every instance of the offending type, so two
        knots holding *different* objects compare equal.

        Args:
            config_values_hash: A value produced by :meth:`config_values_hash`,
                or read back from a stored ``KnotLineage`` row.

        Returns:
            ``True`` when equality may be trusted, ``False`` when it may not.
        """
        if config_values_hash is None:
            return True
        return cls.uncomparable_marker not in config_values_hash
