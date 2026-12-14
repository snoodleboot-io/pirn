"""``DeclarableResource`` — a live resource whose replay identity an operator can declare.

A live resource (a database connector, a memory store, a search backend, an MCP
client, a sandbox, an LLM provider) has no identity a content hash can see: two
connectors of one class may point at different databases, and nothing in the
object proves they don't. So a resource hashes by its per-instance identity token,
unique to the instance and the process, and replay in another process refuses
(:class:`~pirn.recording.replay_mismatch_error.ReplayMismatchError`). That is the
safe direction: a false *mismatch* re-runs nothing silently, while a false *match*
would serve one database's recorded answer to a run against another.

:meth:`DeclarableResource.declare_identity` lets the operator close that gap
explicitly (PIR-851)::

    connector = SqliteConnector(connection=conn).declare_identity("prod-db@v3")

The declared string, with the resource's class, becomes the resource's content
identity, so a run recorded in one process replays in another that declares the
same identity, and refuses when the identity differs. **The operator owns the
claim**: pirn cannot check that two resources declared ``"prod-db@v3"`` really
hold the same data, so bump the identity whenever what the resource returns can
change (a schema migration, a re-index, a new model).

The declared identity is a name, never a secret. It is validated against a
conservative character set (no spaces, ``=``, ``?``, ``&``, ``#`` or ``;``, so a
key-value DSN or a query string cannot be declared), anything shaped like
userinfo is refused (``scheme://user@host``, or a ``:`` before an ``@`` in one
``/``-separated segment, as in ``user:pw@host``; write ``kb/handbook@v3``, not
``kb:handbook@v3``), and a resource that holds a credential refuses an identity
containing it (:meth:`_pirn_identity_secrets`). Nothing else
about the resource — no attribute, header, endpoint or credential — enters the
canonical form.
"""

from __future__ import annotations

import re
from typing import Any, ClassVar, Self

from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.exceptions.pirn_config_error import PirnConfigError


class DeclarableResource(PirnOpaqueValue):
    """Mixin for a live resource whose replay identity an operator may declare.

    Undeclared, the resource hashes by its per-instance identity token, so replay
    in another process refuses. Declared, it hashes by its class and the declared
    string, so every process that declares the same identity matches.
    """

    #: The operator's declared identity; ``None`` until :meth:`declare_identity`.
    #: A class-level default, so a subclass that never calls ``super().__init__``
    #: still reads ``None``.
    _pirn_declared_identity: str | None = None

    #: A declared identity is a short name: a letter or digit, then letters,
    #: digits and ``. _ : / @ + -``, at most 256 characters in all.
    _pirn_identity_pattern: ClassVar[re.Pattern[str]] = re.compile(
        r"[A-Za-z0-9][A-Za-z0-9._:/@+\-]{0,255}"
    )

    #: Userinfo, the shape credentials take in a URL or DSN: ``scheme://`` then an
    #: authority holding ``@``, or a ``:`` followed by ``@`` in one path segment
    #: (``user:password@host``, with or without a scheme).
    _pirn_userinfo_pattern: ClassVar[re.Pattern[str]] = re.compile(r"://[^/]*@|:[^/]*@")

    #: Credentials shorter than this are not searched for in a declared identity,
    #: so a short placeholder secret cannot reject an ordinary name by accident.
    _pirn_min_secret_length: ClassVar[int] = 8

    def declare_identity(self, identity: str) -> Self:
        """Declare what this resource *is*, for hashing and replay, and return it.

        The declaration replaces the resource's identity token in every content
        hash, so a run recorded in one process replays in another that declares
        the same identity. Declare a different identity for anything that can
        answer differently: another database, another index build, another model.

        A resource is declared once. Declaring the same identity again is a no-op;
        declaring a different one raises, so an identity cannot change under a
        run that already hashed it.

        Args:
            identity: A short, secret-free name such as ``"prod-db@v3"`` or
                ``"kb/handbook@2026-12"``.

        Returns:
            This resource, so a declaration can follow construction directly.

        Raises:
            TypeError: If ``identity`` is not a ``str``.
            PirnConfigError: If ``identity`` is empty, too long, uses a character
                outside the allowed set, is shaped like userinfo, contains this
                resource's credential, or differs from an identity already
                declared on this resource.
        """
        if not isinstance(identity, str):
            raise TypeError(
                f"{type(self).__name__}: a declared identity must be a str, "
                f"got {type(identity).__name__}"
            )
        self._pirn_validate_identity(identity)
        current = self._pirn_declared_identity
        if current is not None and current != identity:
            raise PirnConfigError(
                f"{type(self).__name__}: identity already declared as {current!r}; "
                f"refusing to redeclare it as {identity!r}"
            )
        # Set through ``object`` so a frozen dataclass resource can be declared too.
        object.__setattr__(self, "_pirn_declared_identity", identity)
        return self

    @property
    def declared_identity(self) -> str | None:
        """The identity declared with :meth:`declare_identity`, or ``None``."""
        return self._pirn_declared_identity

    def _pirn_validate_identity(self, identity: str) -> None:
        """Refuse an identity that is malformed or could carry a secret."""
        if self._pirn_identity_pattern.fullmatch(identity) is None:
            raise PirnConfigError(
                f"{type(self).__name__}: a declared identity must be 1-256 characters of "
                f"letters, digits and '._:/@+-', starting with a letter or digit; got "
                f"{len(identity)} characters that do not (not shown: it may hold a secret)"
            )
        if self._pirn_userinfo_pattern.search(identity) is not None:
            raise PirnConfigError(
                f"{type(self).__name__}: a declared identity must not hold userinfo "
                "(scheme://user@host or user:password@host); name the resource instead"
            )
        for secret in self._pirn_identity_secrets():
            if len(secret) >= self._pirn_min_secret_length and secret in identity:
                raise PirnConfigError(
                    f"{type(self).__name__}: a declared identity must not contain the "
                    "resource's credential"
                )

    def _pirn_identity_secrets(self) -> tuple[str, ...]:
        """Return the secrets this resource holds, which a declared identity must not contain.

        The default holds none. A resource that carries a credential overrides
        this so :meth:`declare_identity` can refuse an identity that embeds it.
        """
        return ()

    def __pirn_canonical__(self) -> Any:
        """Return the content-hash form: the declared identity, else the identity token.

        Declared, the form is a type tag, the resource's ``module.qualname`` and
        the declared string. The class is part of it so a declaration on one
        kind of resource never matches another kind that happens to share the
        name; nothing else about the resource is read, so no endpoint, header or
        credential can reach lineage through it.

        Undeclared, the form is the per-instance identity token,
        ``<TypeName@identity_token>``, built by
        :meth:`PirnOpaqueValue._pirn_audit_dict` on the base class rather than
        through an overridable method, so a subclass whose audit form is a
        per-class constant or a summary cannot make two resources hash equal.
        """
        identity = self._pirn_declared_identity
        if identity is None:
            return PirnOpaqueValue._pirn_audit_dict(self)
        resource_type = type(self)
        return {
            "__pirn_type__": "declared_resource",
            "resource": f"{resource_type.__module__}.{resource_type.__qualname__}",
            "identity": identity,
        }
