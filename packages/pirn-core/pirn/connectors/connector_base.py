"""``ConnectorBase`` — base class for connectors holding a pooled backend client.

A connector wraps live client state (an HTTP session, a vector-store client, a
database pool) and is therefore opaque at the pirn IO boundary. Concrete
connectors override :meth:`_create_client` to lazily build their backend client
via :meth:`pirn.core.optional_dependency.OptionalDependency.require` (so
importing this module never imports any backend), and
the base provides deterministic, idempotent lifecycle management:

    * construct-once-reuse via :meth:`_get_client` (the pooling lever),
    * deterministic teardown via :meth:`close`,
    * credential scrubbing via :meth:`_clear_credentials`.
"""

from __future__ import annotations

from typing import Any

from pirn.core.declarable_resource import DeclarableResource
from pirn.exceptions.connector_closed_error import ConnectorClosedError
from pirn.exceptions.connector_config_error import ConnectorConfigError
from pirn.security.credential_ref import CredentialRef


class ConnectorBase(DeclarableResource):
    """Base class for connectors that hold a lazily-pooled backend client.

    Replay identity comes from :class:`~pirn.core.declarable_resource.DeclarableResource`.
    :meth:`_pirn_audit_dict` is a per-class constant, so it cannot be the hash:
    two connectors of one class aimed at different endpoints, models or
    databases would hash equal, and replay would serve a recording made against
    one to a run configured with the other (PIR-848). Undeclared, a connector
    therefore hashes by its per-instance identity token, which turns that false
    match into a false mismatch: replay refuses instead of substituting. The
    token holds no configuration, so no credential can reach lineage through
    it, and it does not change when :meth:`_clear_credentials` runs. An operator
    who knows two connectors reach the same backend says so with
    :meth:`~pirn.core.declarable_resource.DeclarableResource.declare_identity`
    (PIR-851); a declared identity may not contain the connector's credential.

    A subclass whose behaviour is fully determined by secret-free configuration
    may override ``__pirn_canonical__`` to return that configuration instead,
    deferring to ``super()`` when an identity is declared.

    The identity is honoured wherever the connector sits: directly, in a
    container, or inside a pydantic model, dataclass or opaque wrapper, whose
    dump renders only :meth:`_pirn_audit_dict` (PIR-853).
    """

    def __init__(self, *, credential: CredentialRef | None = None) -> None:
        """Initialise the connector.

        Args:
            credential: Optional :class:`CredentialRef` used to authenticate the
                backend client. Must be a ``CredentialRef`` or ``None``.

        Raises:
            TypeError: If ``credential`` is neither a ``CredentialRef`` nor
                ``None``.
        """
        if credential is not None and not isinstance(credential, CredentialRef):
            raise TypeError(
                f"credential must be a CredentialRef or None, got {type(credential).__name__}"
            )
        self._credential: CredentialRef | None = credential
        self._client: Any | None = None

    async def _get_client(self) -> Any:
        """Return the pooled client, constructing it once and caching it.

        The client is built lazily on first call via :meth:`_create_client`;
        subsequent calls return the cached instance (construct-once-reuse is the
        pooling lever).
        """
        if self._client is None:
            self._client = await self._create_client()
        return self._client

    async def _create_client(self) -> Any:
        """Build and return the backend client. Overridden by concrete connectors.

        Implementations use :meth:`OptionalDependency.require
        <pirn.core.optional_dependency.OptionalDependency.require>` to lazily
        import their backend.

        Raises:
            NotImplementedError: Always, in the base class.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement _create_client()")

    async def close(self) -> None:
        """Release the pooled client deterministically and idempotently.

        If a client is held, its async ``aclose`` is awaited when present, else
        its sync ``close`` is called; the client reference is then dropped and
        credentials are scrubbed. Calling ``close`` again is a safe no-op.
        """
        client: Any = self._client
        if client is not None:
            if callable(getattr(client, "aclose", None)):
                await client.aclose()
            elif callable(getattr(client, "close", None)):
                client.close()
            self._client = None
        self._clear_credentials()

    def _clear_credentials(self) -> None:
        """Drop the credential reference so the secret becomes GC-able."""
        self._credential = None

    @staticmethod
    def _closed_error(class_name: str) -> ConnectorClosedError:
        """Build the typed error for "used after close" — call sites ``raise`` it.

        One place for the message so every connector reports a closed
        client the same way. Returns rather than raises so a call site
        keeps its own ``raise`` statement, which is what a type checker and
        a reader both expect at the point control actually leaves the
        function.
        """
        return ConnectorClosedError(f"{class_name} is closed")

    @staticmethod
    def _missing_config_error(class_name: str, resource: str) -> ConnectorConfigError:
        """Build the typed error for "no config and no injected *resource*".

        *resource* names the backend object the connector needed and had
        neither a config to build nor an injected instance of (e.g.
        ``"client"``, ``"pool"``, ``"driver"``).
        """
        return ConnectorConfigError(f"{class_name}: missing config and no injected {resource}")

    def _pirn_identity_secrets(self) -> tuple[str, ...]:
        """Return the held credential, which a declared identity must not contain."""
        credential = self._credential
        return () if credential is None else (credential.reveal(),)

    def _pirn_audit_dict(self) -> Any:
        """Return a stable, secret-free audit form.

        The live client is opaque and the raw secret never appears; only the
        connector type and whether a credential is currently held are emitted.
        This is an audit form, not an identity: content hashing goes through
        :meth:`~pirn.core.declarable_resource.DeclarableResource.__pirn_canonical__`.
        """
        return {
            "connector": type(self).__name__,
            "has_credential": self._credential is not None,
        }
