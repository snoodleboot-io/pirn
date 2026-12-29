"""``ValkeyTransport`` — transport backed by Valkey or Redis via ``valkey-glide``.

Supports two key-naming strategies:

content_addressed (default)
    Key = ``pirn:{run_id}:{knot_id}:{hash}``. Each write produces a
    unique, immutable key. Safe for concurrent runs. Cleaned up by
    :meth:`end_run` (deletes all keys for the run) or by TTL if
    cleanup fails.

write_over
    Key = ``pirn:latest:{slot_name}``. Each write replaces whatever was
    previously stored at that key. Intended for "current state"
    semantics: dashboards, model serving, real-time alerting. No per-run
    scoping; the most recent write always wins.

Signing
-------
Anyone who can write to the Valkey/Redis instance can replace a value between
the write and the read, and the default serialiser for an arbitrary object is
pickle.  So every value is stored as a signed
:class:`~pirn.core.transport.transport_envelope.TransportEnvelope` frame —
type name, serialiser name, key and body under one HMAC — and :meth:`read`
verifies it before deserialising anything.  ``signer=`` is required;
``allow_unsigned=True`` (with ``PIRN_ALLOW_UNSIGNED=1``) runs without one and
logs a warning that names the remote-code-execution risk.

Why ``valkey-glide``
--------------------
``valkey-glide`` (the AWS-originated, now Valkey-maintained async client)
supports both the Redis and Valkey protocols transparently, so a single
transport class works with Redis OSS, Valkey, AWS ElastiCache, and
Google Cloud Memorystore. It provides native asyncio support, cluster
mode, TLS, and connection pooling.

Install: ``pip install "pirn-core[valkey]"``
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any, ClassVar

from pirn.backends.signer import Signer
from pirn.backends.signing_requirement import SigningRequirement
from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.data_transport import DataTransport
from pirn.core.transport.serializers.serializer_registry import SerializerRegistry
from pirn.core.transport.transport_envelope import TransportEnvelope
from pirn.core.transport.transport_error import TransportError
from pirn.core.transport.transport_handle import TransportHandle


class ValkeyTransport(DataTransport):
    """Store knot outputs in Valkey or Redis using ``valkey-glide``.

    Parameters
    ----------
    host:
        Hostname of the Valkey/Redis server.
    port:
        Port number. Defaults to 6379.
    ttl_sec:
        Time-to-live in seconds applied to every written key. Acts as a
        safety net: keys are deleted by :meth:`end_run` on normal
        completion, but TTL ensures cleanup even after a process crash.
        Defaults to 3600 (1 hour). Set to 0 to disable TTL.
    mode:
        ``"content_addressed"`` (default) or ``"write_over"``. In
        ``write_over`` mode, *slot_name* is required.
    slot_name:
        Named slot used when *mode* is ``"write_over"``. The same key
        is overwritten on every run.
    cluster_mode:
        If True, use ``GlideClusterClient`` instead of ``GlideClient``.
    tls:
        If True, enable TLS for the connection.
    signer:
        Signs every value on write and verifies it before deserialising on
        read.  Required unless *allow_unsigned* is True.
    allow_unsigned:
        Run without a signer.  Requires ``PIRN_ALLOW_UNSIGNED=1`` and logs a
        warning: anyone who can write to the instance can then run code in
        this process.
    serializer_registry:
        Registry of type→serialiser mappings. Defaults to
        :meth:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry.default`.
    """

    _log: ClassVar[logging.Logger] = logging.getLogger(__name__)

    _key_prefix = "pirn"

    def __init__(
        self,
        *,
        host: str,
        port: int = 6379,
        ttl_sec: int = 3600,
        mode: str = "content_addressed",
        slot_name: str = "",
        cluster_mode: bool = False,
        tls: bool = False,
        signer: Signer | None = None,
        allow_unsigned: bool = False,
        serializer_registry: SerializerRegistry | None = None,
    ) -> None:
        SigningRequirement.enforce(
            "ValkeyTransport", signer=signer, allow_unsigned=allow_unsigned, sink="pickle.loads"
        )
        if mode not in {"content_addressed", "write_over"}:
            raise ValueError(
                f"ValkeyTransport: mode must be 'content_addressed' or 'write_over', got {mode!r}"
            )
        if mode == "write_over" and not slot_name:
            raise ValueError("ValkeyTransport: slot_name is required when mode='write_over'")
        self._host = host
        self._port = port
        self._ttl_sec = ttl_sec
        self._mode = mode
        self._slot_name = slot_name
        self._cluster_mode = cluster_mode
        self._tls = tls
        self._envelope = TransportEnvelope(
            "ValkeyTransport",
            registry=serializer_registry or SerializerRegistry.default(),
            signer=signer,
        )
        self._client: Any = None
        self._run_keys: dict[str, list[str]] = {}

    @property
    def transport_id(self) -> str:
        return f"valkey:{self._host}:{self._port}:{self._mode}"

    async def begin_run(self, run_id: str) -> None:
        self._client = await self._connect()
        self._run_keys[run_id] = []

    async def write(self, run_id: str, knot_id: str, value: Any) -> TransportHandle:
        if self._client is None:
            raise TransportError("ValkeyTransport: begin_run() must be called before write()")
        try:
            serialised = self._envelope.serialise(value)
        except Exception as exc:
            raise TransportError(
                f"ValkeyTransport: failed to serialise output of knot {knot_id!r}: {exc}"
            ) from exc
        content_hash = hashlib.sha256(serialised.body).hexdigest()[:16]
        key = self._make_key(run_id, knot_id, content_hash)
        payload = self._envelope.seal(serialised, key=key)
        try:
            if self._ttl_sec > 0:
                await self._client.set(key, payload, expiry=("EX", self._ttl_sec))
            else:
                await self._client.set(key, payload)
        except Exception as exc:
            raise TransportError(f"ValkeyTransport: failed to write key {key!r}: {exc}") from exc
        if self._mode == "content_addressed":
            self._run_keys.setdefault(run_id, []).append(key)
        return TransportHandle(
            transport_id=self.transport_id,
            key=key,
            type_name=serialised.type_name,
            size_bytes=len(serialised.body),
            checksum=content_hash,
        )

    async def read(self, handle: TransportHandle) -> Any:
        if self._client is None:
            raise TransportError("ValkeyTransport: begin_run() must be called before read()")
        try:
            raw = await self._client.get(handle.key)
        except Exception as exc:
            raise TransportError(
                f"ValkeyTransport: failed to read key {handle.key!r}: {exc}"
            ) from exc
        if raw is None:
            raise TransportError(
                f"ValkeyTransport: key {handle.key!r} not found. "
                "The value may have expired or been evicted."
            )
        return self._envelope.open(bytes(raw), key=handle.key, type_name=handle.type_name)

    async def exists(self, handle: TransportHandle) -> bool:
        if self._client is None:
            return False
        try:
            result = await self._client.exists([handle.key])
            return bool(result)
        except Exception:
            ValkeyTransport._log.warning(
                "ValkeyTransport: EXISTS for key %r raised; reporting as not found",
                handle.key,
                exc_info=True,
            )
            return False

    async def end_run(self, run_id: str, *, success: bool) -> None:
        keys = self._run_keys.pop(run_id, [])
        if not keys or self._client is None:
            return
        try:
            await self._client.delete(keys)
        except Exception as exc:
            ValkeyTransport._log.warning(
                "ValkeyTransport: failed to delete %d keys for run %s: %s",
                len(keys),
                run_id,
                exc,
            )

    def _make_key(self, run_id: str, knot_id: str, content_hash: str) -> str:
        if self._mode == "write_over":
            return f"{self._key_prefix}:latest:{self._slot_name}"
        safe_knot = knot_id.replace("/", "_").replace(":", "_")
        safe_run = run_id.replace("/", "_")
        return f"{self._key_prefix}:{safe_run}:{safe_knot}:{content_hash}"

    async def _connect(self) -> Any:
        glide = OptionalDependency.require("glide", extra="valkey")
        try:
            addresses = [glide.NodeAddress(host=self._host, port=self._port)]
            if self._cluster_mode:
                config = glide.GlideClusterClientConfiguration(
                    addresses=addresses,
                    use_tls=self._tls,
                )
                return await glide.GlideClusterClient.create(config)
            config = glide.GlideClientConfiguration(
                addresses=addresses,
                use_tls=self._tls,
            )
            return await glide.GlideClient.create(config)
        except Exception as exc:
            raise TransportError(
                f"ValkeyTransport: failed to connect to {self._host}:{self._port}: {exc}"
            ) from exc
