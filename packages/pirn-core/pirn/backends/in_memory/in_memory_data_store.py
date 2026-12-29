from __future__ import annotations

import logging
from collections import OrderedDict
from threading import Lock
from typing import Any, ClassVar

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.value_codec import ValueCodec
from pirn.backends.base.value_retention import ValueRetention
from pirn.core.value_sizer import ValueSizer
from pirn.exceptions.value_evicted_error import ValueEvictedError


class InMemoryDataStore(DataStore):
    """In-memory DataStore.

    Holds intermediate values keyed by content hash.  Scrubbing is
    immediate and irreversible.

    Being ephemeral, it keeps a **bounded** working set: past ``max_values``
    values, or past ``max_total_bytes`` of estimated in-memory size, the least
    recently used value is evicted.  The bound is declared via
    :attr:`retention` rather than inferred from the class, so a caller that
    would otherwise grow the value plane without limit can write to it safely.
    ``LoopSubTapestry`` is the case that needs this — an open-ended
    conversational loop produces a fresh set of values every turn, and since
    PIR-837 those land in the outer tapestry's store rather than in a
    throwaway one.  See PIR-839.

    **Two ceilings, both enforced (PIR-904).**  The byte budget
    (``max_total_bytes``, default :attr:`default_max_total_bytes` = 256 MiB) is
    the one that bounds memory: a count alone let a default ``Tapestry()`` keep
    10 000 values of any size, ~10 GB for 1 MiB outputs.  The count ceiling stays
    because the budget is an *estimate*
    (:class:`~pirn.core.value_sizer.ValueSizer`, read off ``nbytes``, frame
    memory usage, string length, or a bounded walk of a container) and cannot
    see per-entry overhead: a flood of tiny values would otherwise grow the
    index and the eviction tombstones without bound.  A single value larger
    than the whole budget is still stored — evicting everything else to make
    room — and is itself evicted by the next write: refusing it would turn a
    memory budget into a correctness failure for the run that produced it.

    Eviction is **least-recently-used, not oldest-first**, which is where this
    differs from ``InMemoryHistory``.  Runs are a log — the oldest is the one
    you are most willing to lose.  Values are content-addressed operands, and
    age says nothing about whether anything still references them: a loop's
    invariant inputs are written once on turn one and read on every turn
    after.  Recency of *access* is the only signal the store has, so reads
    refresh a value and only genuinely idle values are dropped.

    ``has()`` deliberately does **not** count as an access.  It is a probe,
    and a probe that mutates eviction order would let a bystander keep dead
    values resident.
    """

    #: Default retained-value ceiling.  Sized so normal use never evicts.
    default_max_values: ClassVar[int] = 10_000
    #: Default byte budget of the retained working set (estimated in-memory size).
    default_max_total_bytes: ClassVar[int] = 256 * 1024 * 1024

    _log: ClassVar[logging.Logger] = logging.getLogger(__name__)

    def __init__(
        self,
        *,
        max_values: int | None = None,
        max_value_bytes: int | None = None,
        max_total_bytes: int | None = None,
    ) -> None:
        """Initialise the store.

        Args:
            max_values: Retained-value ceiling.  Defaults to
                :attr:`default_max_values`.  Pass an explicit value to tighten
                it for a long-running session.
            max_value_bytes: Largest value the store keeps; a larger one is
                declined and recomputed on replay instead (PIR-885).  ``None``
                (the default) for no limit.  A value that knows its size (an
                array's ``nbytes``, a frame's memory usage, ``bytes``/``str``
                length, a builtin container of those) is measured by it; only
                an opaque object is encoded, the way a durable store would,
                purely to measure it.
            max_total_bytes: Byte budget of the whole working set, by estimated
                in-memory size; least recently used values are evicted past it.
                Defaults to :attr:`default_max_total_bytes` (256 MiB).

        Raises:
            ValueError: If ``max_values``, ``max_value_bytes`` or
                ``max_total_bytes`` is not positive.
        """
        if max_values is not None and max_values <= 0:
            raise ValueError(f"InMemoryDataStore: max_values must be positive, got {max_values!r}")
        if max_total_bytes is not None and max_total_bytes <= 0:
            raise ValueError(
                f"InMemoryDataStore: max_total_bytes must be positive, got {max_total_bytes!r}"
            )
        self._max_total_bytes: int = (
            InMemoryDataStore.default_max_total_bytes
            if max_total_bytes is None
            else max_total_bytes
        )
        self._max_values: int = (
            InMemoryDataStore.default_max_values if max_values is None else max_values
        )
        self._retention = ValueRetention(
            max_values=self._max_values,
            max_value_bytes=max_value_bytes,
            max_total_bytes=self._max_total_bytes,
        )
        self._codec: ValueCodec | None = ValueCodec() if max_value_bytes is not None else None
        self._values: OrderedDict[str, Any] = OrderedDict()
        # Estimated size of each held value, and their running total.
        self._sizes: dict[str, int] = {}
        self._total_bytes = 0
        # Hashes this store evicted, so a later read can say *why* the value
        # is gone instead of leaving the caller to guess between an eviction,
        # a typo and the wrong store.  Bounded by the same ceiling: a
        # tombstone is one hash string, so this keeps the store's footprint
        # O(max_values) rather than reintroducing the growth it exists to
        # report on.  Past that many further evictions a tombstone is itself
        # dropped and the read degrades to a plain `KeyError`.  The read still
        # *fails* — which is the guarantee — it just stops being able to name
        # the reason.
        self._evicted: OrderedDict[str, None] = OrderedDict()
        self._lock = Lock()

    @property
    def retention(self) -> ValueRetention:
        """Declare the bounded working set this store keeps."""
        return self._retention

    async def put(self, content_hash: str, value: Any) -> bool:
        """Store a value under its content hash.

        Evicts least recently used values once the retained count exceeds
        ``max_values`` or their estimated size exceeds ``max_total_bytes``.

        Args:
            content_hash: Content-addressable key for the value.
            value: Arbitrary Python object to store.

        Returns:
            ``True`` if stored; ``False`` if the value's serialized size
            exceeds ``max_value_bytes``.
        """
        size = ValueSizer.estimate(value)
        if self._is_oversize(value, size):
            return False
        with self._lock:
            self._total_bytes += size - self._sizes.get(content_hash, 0)
            self._sizes[content_hash] = size
            self._values[content_hash] = value
            self._values.move_to_end(content_hash)
            # Re-writing a hash makes it present again, so its tombstone is
            # now a lie.  Content addressing guarantees the value is the same
            # one that was evicted.
            self._evicted.pop(content_hash, None)
            self._evict_to_bound()
        return True

    def _is_oversize(self, value: Any, estimate: int) -> bool:
        """True if a size limit is set and *value* is larger than it.

        A value that knows its own size is measured by *estimate*; only an
        opaque object is encoded to measure it.  A value the codec cannot
        serialize at all (a lock, an open handle) is kept: this store holds
        live objects, so being unserializable is no reason to refuse one, and
        its size is unknowable anyway.
        """
        limit = self._retention.max_value_bytes
        if limit is None or self._codec is None:
            return False
        if ValueSizer.is_measurable(value):
            return estimate > limit
        try:
            size = len(self._codec.encode(value))
        except Exception as unmeasurable:
            # Any serializer failure means "cannot measure"; the live object
            # is kept regardless, and the reason is logged, not swallowed.
            InMemoryDataStore._log.debug(
                "cannot measure %s for max_value_bytes; keeping it: %s",
                type(value).__name__,
                unmeasurable,
            )
            return False
        return size > limit

    async def get(self, content_hash: str) -> Any:
        """Retrieve a value by its content hash, refreshing its recency.

        Args:
            content_hash: Hash previously passed to :meth:`put`.

        Returns:
            The stored Python object.

        Raises:
            ValueEvictedError: If a value was stored under ``content_hash``
                and this store dropped it to stay within ``max_values`` or
                ``max_total_bytes``.  It is a ``KeyError`` subclass.
            KeyError: If no value was ever stored under ``content_hash``, or
                it was explicitly scrubbed.
        """
        return self.get_blocking(content_hash)

    def get_blocking(self, content_hash: str) -> Any:
        """:meth:`get` without an event loop: a dictionary lookup, refreshing recency.

        Raises:
            ValueEvictedError: As :meth:`get`.
            KeyError: As :meth:`get`.
        """
        with self._lock:
            if content_hash not in self._values:
                if content_hash in self._evicted:
                    raise ValueEvictedError(
                        content_hash=content_hash,
                        ceiling=(f"{self._max_values} values / {self._max_total_bytes} bytes"),
                        store_name=type(self).__name__,
                    )
                raise KeyError(content_hash)
            self._values.move_to_end(content_hash)
            return self._values[content_hash]

    async def has(self, content_hash: str) -> bool:
        """Return ``True`` if a value is stored under ``content_hash``.

        A probe, not an access: it does not refresh the value's recency, so
        checking for a value cannot keep it alive.

        Args:
            content_hash: Hash to check.

        Returns:
            ``True`` if present, ``False`` otherwise — including when the
            value was evicted, which is indistinguishable from absent by
            design.  Callers that need the distinction read with :meth:`get`
            and catch ``ValueEvictedError``.
        """
        with self._lock:
            return content_hash in self._values

    async def scrub(self, content_hash: str) -> None:
        """Remove the value stored under ``content_hash``, if present.

        Scrubbing is the caller's own decision, so it leaves no eviction
        tombstone: a later read reports a plain missing key rather than
        blaming a ceiling that had nothing to do with it.

        Args:
            content_hash: Hash of the value to remove.
        """
        with self._lock:
            self._values.pop(content_hash, None)
            self._total_bytes -= self._sizes.pop(content_hash, 0)
            self._evicted.pop(content_hash, None)

    def _evict_to_bound(self) -> None:
        """Drop least-recently-used values until within both ceilings.

        The value just written is the most recent, so it is the last to go:
        it survives even when it alone exceeds the byte budget.

        Caller must hold ``self._lock``.
        """
        while len(self._values) > self._max_values or (
            self._total_bytes > self._max_total_bytes and len(self._values) > 1
        ):
            evicted_hash, _ = self._values.popitem(last=False)
            self._total_bytes -= self._sizes.pop(evicted_hash, 0)
            self._evicted[evicted_hash] = None
            while len(self._evicted) > self._max_values:
                self._evicted.popitem(last=False)
