"""What must agree for two knot invocations to be the same computation."""

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar

from pirn.core.content_hasher import ContentHasher

if TYPE_CHECKING:
    from pirn.core.knot import Knot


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
      replays across processes under it (PIR-851).  Known gap
      (PIR-853): inside a pydantic model literal, a value is hashed through
      ``model_dump`` and so its audit form, which for a connector is a
      per-class constant; such a literal can still false-match;
    * a fully opaque object with no pydantic schema canonicalises to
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
        return ContentHasher.hash(values)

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
