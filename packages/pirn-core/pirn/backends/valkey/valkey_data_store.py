from __future__ import annotations

import logging
import os
from typing import TYPE_CHECKING, Any, ClassVar

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.value_codec import ValueCodec
from pirn.backends.base.value_retention import ValueRetention
from pirn.backends.signer import Signer
from pirn.backends.valkey.lazy_client import LazyClient
from pirn.core.optional_dependency import OptionalDependency

if TYPE_CHECKING:
    from glide import ExpirySet, GlideClient, GlideClientConfiguration


class ValKeyDataStore(DataStore):
    """DataStore backed by ValKey.

    Values are encoded by :class:`~pirn.backends.base.value_codec.ValueCodec`
    (``.npy`` for arrays, Arrow IPC for frames, cloudpickle otherwise) and
    stored under their content hash.  Optional HMAC signing guards against
    tampered values at rest.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    _prefix = "pirn:data:"

    def __init__(
        self,
        *,
        client: GlideClient | None = None,
        config: GlideClientConfiguration | None = None,
        ttl_seconds: int | None = None,
        signer: Signer | None = None,
        allow_unsigned: bool = False,
        max_value_bytes: int | None = None,
    ) -> None:
        """Initialise the data store.

        Args:
            client: An existing ``GlideClient`` instance to reuse.
            config: A ``GlideClientConfiguration`` used to create a client
                lazily on first use.  Mutually exclusive with ``client``.
            ttl_seconds: Optional TTL applied to every key on write.  If
                ``None``, keys do not expire automatically.
            signer: An ``Signer`` instance for HMAC payload signing.
                Required unless ``allow_unsigned=True`` is set.
            allow_unsigned: If ``True``, the store operates without signing.
                Requires ``PIRN_ALLOW_UNSIGNED=1`` in the environment.
            max_value_bytes: Largest serialized value, in bytes before
                signing, the store accepts; a larger value is declined and
                recomputed on replay instead (PIR-885).  ``None`` for no limit.

        Raises:
            ValueError: If neither ``signer`` nor ``allow_unsigned=True`` is
                provided, if ``allow_unsigned=True`` is set without the
                required environment variable, or if ``max_value_bytes`` is
                not positive.
            TypeError: If neither ``client`` nor ``config`` is provided.
        """
        self._retention = ValueRetention(max_value_bytes=max_value_bytes)
        if signer is None and not allow_unsigned:
            raise ValueError(
                "ValKeyDataStore: refusing to construct an unsigned store. "
                "cloudpickle.loads on attacker-controlled bytes is a "
                "remote-code-execution sink. Pass a `signer=` (production) "
                "or `allow_unsigned=True` (single-tenant dev / test only) "
                "to acknowledge the trust-boundary assumption."
            )
        if signer is None and allow_unsigned:
            if os.environ.get("PIRN_ALLOW_UNSIGNED") != "1":
                raise ValueError(
                    "ValKeyDataStore: allow_unsigned=True requires the environment "
                    "variable PIRN_ALLOW_UNSIGNED=1 to be set. "
                    "This prevents accidental unsigned stores in production. "
                    "Set PIRN_ALLOW_UNSIGNED=1 only in development or test environments."
                )
            ValKeyDataStore._logger.warning(
                "ValKeyDataStore constructed without HMAC signing (allow_unsigned=True). "
                "cloudpickle.loads on attacker-controlled bytes is an RCE sink. "
                "Ensure the backing store is within the same trust boundary as this process.",
            )
        self._client = LazyClient(client=client, config=config)
        self._ttl = ttl_seconds
        self.__signer = signer
        self.__codec = ValueCodec()

    @property
    def retention(self) -> ValueRetention:
        """Unbounded in count (keys expire by TTL, not by a ceiling); size as configured."""
        return self._retention

    def _key(self, content_hash: str) -> str:
        """Build the full ValKey key for a content hash.

        Args:
            content_hash: SHA-256 hex digest.

        Returns:
            Key string with the ``pirn:data:`` prefix.
        """
        return f"{self._prefix}{content_hash}"

    async def put(self, content_hash: str, value: Any) -> bool:
        """Serialize and store a value under its content hash.

        If a TTL was configured at construction the key is written with
        that expiry.

        Args:
            content_hash: Content-addressable key for the value.
            value: Arbitrary Python object to persist.

        Returns:
            ``True`` if written; ``False`` if the payload exceeds
            ``max_value_bytes`` and was not written.
        """
        payload = self.__codec.encode(value)
        limit = self._retention.max_value_bytes
        if limit is not None and len(payload) > limit:
            return False
        if self.__signer is not None:
            payload = self.__signer.sign(payload)
        client = await self._client.get()
        if self._ttl is not None:
            glide = OptionalDependency.require("glide", extra="valkey")
            expiry: ExpirySet = glide.ExpirySet(glide.ExpiryType.SEC, self._ttl)
            await client.set(self._key(content_hash), payload, expiry=expiry)
        else:
            await client.set(self._key(content_hash), payload)
        return True

    async def get(self, content_hash: str) -> Any:
        """Retrieve and deserialize the value stored under ``content_hash``.

        Args:
            content_hash: Hash previously passed to :meth:`put`.

        Returns:
            The deserialized Python object.

        Raises:
            KeyError: If no value is stored under ``content_hash``.
            ValueError: If signature verification fails.
        """
        client = await self._client.get()
        payload = await client.get(self._key(content_hash))
        if payload is None:
            raise KeyError(content_hash)
        if self.__signer is not None:
            payload = self.__signer.verify(payload)
        return self.__codec.decode(payload)

    def get_blocking(self, content_hash: str) -> Any:
        """:meth:`get` without the caller's event loop (see :meth:`DataStore.get_blocking`).

        A Glide client belongs to the loop that created it.  With a client
        configuration the read uses a throwaway client created for it on a
        private loop; an injected client is used as is, which works only when
        it is not bound to a loop that is busy waiting on this call.
        """
        if self._client.config is None:
            return super().get_blocking(content_hash)
        return DataStore._run_privately(  # pyright: ignore[reportPrivateUsage]  # the base class's own helper
            lambda: self._get_with_fresh_client(content_hash)
        )

    async def _get_with_fresh_client(self, content_hash: str) -> Any:
        fresh = LazyClient(config=self._client.config)
        try:
            client = await fresh.get()
            payload = await client.get(self._key(content_hash))
        finally:
            await fresh.close()
        if payload is None:
            raise KeyError(content_hash)
        if self.__signer is not None:
            payload = self.__signer.verify(payload)
        return self.__codec.decode(payload)

    async def has(self, content_hash: str) -> bool:
        """Return ``True`` if a value is stored under ``content_hash``.

        Args:
            content_hash: Hash to check.

        Returns:
            ``True`` if present, ``False`` otherwise.
        """
        client = await self._client.get()
        return bool(await client.exists([self._key(content_hash)]))

    async def scrub(self, content_hash: str) -> None:
        """Delete the value stored under ``content_hash``.

        Lineage records that reference the hash remain intact.

        Args:
            content_hash: Hash of the value to remove.
        """
        client = await self._client.get()
        await client.delete([self._key(content_hash)])

    async def close(self) -> None:
        """Close the underlying ValKey client if it was created internally."""
        await self._client.close()
