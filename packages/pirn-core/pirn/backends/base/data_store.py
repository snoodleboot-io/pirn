from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from pirn.backends.base.value_retention import ValueRetention
from pirn.core.pirn_opaque_value import PirnOpaqueValue


class DataStore(PirnOpaqueValue):
    """Interface: where intermediate values live, keyed by content hash.

    Lineage references values by hash; the data store holds them by hash.
    Scrubbing values from the data store does not affect lineage.

    Implementations inherit from this class and override all methods.

    Mixes in :class:`~pirn.core.pirn_opaque_value.PirnOpaqueValue` (ADR
    "agents speaks core" WS3) so a ``Knot.process()`` can declare a
    ``DataStore`` as a typed parameter: without it, ``Knot._build_adapters``
    cannot build a pydantic ``TypeAdapter`` for the type and construction
    raises ``PydanticSchemaGenerationError`` for any knot that wants to
    consume the data plane directly (e.g. a lineage-based recall knot). The
    default identity-keyed ``_pirn_audit_dict`` is right here, the same as
    every other live-resource base (``ConnectorBase``, LLM/embedding
    providers): a backend is stateful and not usefully summarised as a flat
    dict.
    """

    @property
    def retention(self) -> ValueRetention:
        """Declare how many values this backend keeps.

        Defaults to durable and unbounded, which is right for a real store.
        An ephemeral backend overrides this to declare its ceiling, so a
        caller that would otherwise grow the value plane without limit —
        ``LoopSubTapestry``, whose conversational flows produce a fresh set of
        values every turn — writes into a bounded working set instead.

        This exists so the engine never has to ask what *class* a store is,
        mirroring :attr:`pirn.backends.base.run_history.RunHistory.retention`
        on the lineage plane.  See PIR-839.  A store with a per-value size
        limit declares it here too, as ``max_value_bytes`` (PIR-885).
        """
        return ValueRetention()

    async def put(self, content_hash: str, value: Any) -> bool:
        """Persist a value under its content hash, unless it is too large.

        A store that declares ``retention.max_value_bytes`` measures the
        value as it serialises it and declines one over the limit.  Declining
        is not an error: the engine records the lineage row as "value not
        stored", and a replay recomputes the value and verifies it by hash
        (PIR-885).

        Args:
            content_hash: SHA-256 hex digest (with or without ``sha256:`` prefix)
                that uniquely identifies the serialized value.
            value: Arbitrary Python object to store.

        Returns:
            ``True`` if the value was written, ``False`` if the store declined
            it as larger than its ``max_value_bytes``.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement put()")

    async def get(self, content_hash: str) -> Any:
        """Retrieve a value by its content hash.

        Args:
            content_hash: Hash previously passed to :meth:`put`.

        Returns:
            The stored value.

        Raises:
            KeyError: If no value is stored under ``content_hash``.  A bounded
                backend that dropped the value under its own ceiling raises
                :class:`pirn.exceptions.value_evicted_error.ValueEvictedError`,
                a ``KeyError`` subclass, so the caller can tell "this store
                let it go" from "this was never here".  A read that cannot be
                satisfied always raises; it never returns ``None`` or a
                default that could be mistaken for a stored value.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement get()")

    def get_blocking(self, content_hash: str) -> Any:
        """Retrieve a value synchronously — the read behind ``RunResult.outputs``.

        ``RunResult.outputs`` is a plain mapping, and an intermediate value a
        run no longer holds is read from here when it is looked up (PIR-904),
        often from inside a coroutine that is itself running on the event
        loop, where awaiting :meth:`get` is impossible.  The default runs
        :meth:`get` to completion on a private event loop in a worker thread,
        so it is safe on or off a loop thread.  A backend that can read
        without a loop (in-memory, local disk) overrides it with a direct
        read; one whose client is bound to the loop that created it builds a
        throwaway client for the read instead.

        Args:
            content_hash: Hash previously passed to :meth:`put`.

        Returns:
            The stored value.

        Raises:
            KeyError: As :meth:`get`.
        """
        return DataStore._run_privately(lambda: self.get(content_hash))

    @staticmethod
    def _run_privately(make: Callable[[], Coroutine[Any, Any, Any]]) -> Any:
        """Run the coroutine ``make()`` builds on a fresh loop in a worker thread."""
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="pirn-store-read") as pool:
            return pool.submit(asyncio.run, make()).result()

    async def has(self, content_hash: str) -> bool:
        """Return ``True`` if a value is stored under ``content_hash``.

        Args:
            content_hash: Hash to check.

        Returns:
            ``True`` if present, ``False`` otherwise.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement has()")

    async def scrub(self, content_hash: str) -> None:
        """Remove a value.  Lineage referencing it remains intact."""
        raise NotImplementedError(f"{type(self).__name__} must implement scrub()")

    async def close(self) -> None:
        """Release any client or connection the store holds open.

        A no-op by default: an in-memory or local-disk store has nothing to
        release. Backends that keep a live client (the cloud object stores,
        ValKey) override it. ``Tapestry.close()`` — and therefore
        ``async with Tapestry() as t:`` — awaits this, and a closed store must
        stay usable: the next operation lazily reopens what ``close()``
        released, so a store shared between tapestries is never left dead by
        the first one to exit (PIR-869).
        """
        return None
