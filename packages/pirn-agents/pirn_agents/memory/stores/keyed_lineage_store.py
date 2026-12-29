"""``KeyedLineageStore`` — a caller-chosen key is a knot id, not a KV slot.

ADR "agents speaks core" WS3 part 4. Retires the reason
:class:`~pirn_agents.memory.stores.data_store_memory_store.DataStoreMemoryStore`
hashed a caller's logical key into a content hash and ``MemoryStoreKeyIndex``
existed at all: a keyed identity does not need a hashed slot in a key-value
table when the engine already gives every knot a stable, queryable identity.

The mapping:

* **write** — a caller-chosen ``f"{namespace}:{key}"`` becomes a
  ``KnotConfig.id``; :meth:`put` content-addresses the value into the
  ``DataStore`` and appends one ``KnotLineage`` row (the row a one-knot
  ``Parameter`` run would have recorded) via ``RunHistory.record_run``. It used
  to build and run a whole ``Tapestry`` per write (31-47 ms); the direct path
  records the same row without the engine. A write made inside a run
  records that run in ``parent_run_id`` and ``run_path`` and takes its
  ``actor``. The row's ``dispatcher`` is this class's name and ``source_hash`` is ``None`` (no knot ran, so no source
  snapshot is taken).
* **read** — "the current value under this key" is
  ``RunHistory.query_latest_lineage_by_knot_id(f"{namespace}:{key}")`` (core's
  keyed-identity seam, ADR WS3 part 4) → ``DataStore.get(output_hash)``.
  Every write is a new row, so the full history under a key is never lost —
  ``get`` reads the newest one.

What this does **not** give you, and why:

* **Delete** has no lineage equivalent (there is no "unrecord a run"), so
  :meth:`delete` writes a tombstone value instead — :meth:`get` treats it as
  absent. A deleted-then-rewritten key still has its full history in
  ``RunHistory`` for anyone who wants it; ordinary readers just see "absent,
  then present again".
* **Enumeration** ("every key ever written under a namespace") has no
  ``RunHistory`` query either — lineage is looked up by an exact knot id, not
  listed by prefix. A caller that needs to enumerate keys needs an explicit
  index.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, ClassVar

from pirn.backends.base.data_store import DataStore
from pirn.backends.base.run_history import RunHistory
from pirn.core.content_hasher import ContentHasher
from pirn.core.execution_plane import ExecutionPlane
from pirn.core.identity.chained_identity_resolver import ChainedIdentityResolver
from pirn.core.identity.env_identity_resolver import EnvIdentityResolver
from pirn.core.identity.identity_resolver import IdentityResolver
from pirn.core.identity.os_identity_resolver import OsIdentityResolver
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_lineage import KnotLineage
from pirn.core.parameter import Parameter
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_nesting import RunNesting
from pirn.core.run_outputs import RunOutputs
from pirn.core.run_result import RunResult
from pirn.tapestry import Tapestry


class KeyedLineageStore(PirnOpaqueValue):
    """Read/write a caller-keyed identity as a knot id, backed by lineage.

    Mixes in :class:`~pirn.core.pirn_opaque_value.PirnOpaqueValue` (the same
    treatment :class:`~pirn_agents.memory.stores.memory_store.MemoryStore`
    gets) so a knot can declare it directly as a typed ``process()``
    parameter: IO validation only needs ``isinstance(value, cls)``, not a
    descent into the wrapped ``RunHistory``/``DataStore``.
    """

    #: Sentinel written by :meth:`delete`; :meth:`get` treats a value with
    #: this shape as absent rather than returning it.
    _tombstone: ClassVar[Mapping[str, Any]] = {"__keyed_lineage_store_deleted__": True}

    #: Characters :meth:`_escape_identity_component` passes through
    #: unescaped. Deliberately excludes ``.`` and ``:`` even though
    #: ``KnotConfig.id`` allows them — both are meaningful to the escaping
    #: scheme itself (the escape leader and the namespace/key separator,
    #: respectively), so both must always be escaped when they appear
    #: *inside* a caller's namespace or key.
    _identity_safe_chars: ClassVar[frozenset[str]] = frozenset(
        "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-"
    )

    def __init__(self, *, history: RunHistory, data_store: DataStore) -> None:
        """Bind the store to the ``RunHistory``/``DataStore`` pair it reads and writes.

        Raises:
            TypeError: If ``history`` is not a ``RunHistory`` or ``data_store``
                is not a ``DataStore``.
        """
        if not isinstance(history, RunHistory):
            raise TypeError(
                f"KeyedLineageStore: history must be a RunHistory, got {type(history).__name__}"
            )
        if not isinstance(data_store, DataStore):
            raise TypeError(
                f"KeyedLineageStore: data_store must be a DataStore, "
                f"got {type(data_store).__name__}"
            )
        self._history = history
        self._data_store = data_store
        # The chain a default ``Tapestry`` resolves a run's actor with.
        self._identity_resolver: IdentityResolver = ChainedIdentityResolver(
            [EnvIdentityResolver(), OsIdentityResolver()]
        )

    @property
    def history(self) -> RunHistory:
        return self._history

    @property
    def data_store(self) -> DataStore:
        return self._data_store

    @classmethod
    def _escape_identity_component(cls, component: str) -> str:
        """Escape ``component`` into the charset a ``KnotConfig.id`` allows.

        Every byte outside :attr:`_identity_safe_chars` becomes ``.xx`` (its
        lowercase hex value, UTF-8 encoded) — including ``.`` and ``:`` — so
        the output contains a bare ``.`` or ``:`` only where this method or
        :meth:`identity` put one, never as a leftover from the caller's own
        text.
        """
        escaped: list[str] = []
        for char in component:
            if char in cls._identity_safe_chars:
                escaped.append(char)
            else:
                escaped.extend(f".{byte:02x}" for byte in char.encode("utf-8"))
        return "".join(escaped)

    @classmethod
    def identity(cls, namespace: str, key: str) -> str:
        """Return the knot id a ``(namespace, key)`` pair maps to.

        ``KnotConfig.id`` only allows ``[a-zA-Z0-9_.:-]``, but a caller's key
        is arbitrary — filesystem-hostile keys (``"../../etc/passwd"``,
        ``"a/b/c"``, spaces, unicode, ``"?*<>|"``) are exactly what a
        MemoryStore consumer already passes today. Each component is escaped
        independently before being joined: any byte outside
        ``[a-zA-Z0-9_-]`` — including a literal ``.`` or ``:``, so an escape
        sequence can never be mistaken for one the caller wrote, and a colon
        inside one component can never be mistaken for the namespace/key
        separator this method inserts — becomes ``.xx`` (its lowercase hex
        byte, UTF-8 encoded). A plain identifier (``"ns"``, ``"k1"``) round
        trips unescaped, so existing readable ids are unaffected.

        Raises:
            ValueError: If ``namespace`` or ``key`` is empty.
        """
        if not namespace:
            raise ValueError("KeyedLineageStore.identity: namespace must be non-empty")
        if not key:
            raise ValueError("KeyedLineageStore.identity: key must be non-empty")
        return f"{cls._escape_identity_component(namespace)}:{cls._escape_identity_component(key)}"

    async def put(self, *, namespace: str, key: str, value: Any) -> str:
        """Write ``value`` as the current value under ``(namespace, key)``.

        Args:
            namespace: Logical grouping for the key.
            key: The caller-chosen identity within ``namespace``.
            value: Any value the engine can content-address (a mapping is
                recommended — it hashes deterministically and every existing
                keyed caller already speaks in mappings).

        Returns:
            The knot id the value was recorded under (``f"{namespace}:{key}"``).
        """
        identity = self.identity(namespace, key)
        output_hash = ContentHasher.hash(value)
        config = KnotConfig(id=identity)
        started = datetime.now(UTC)
        stored = await self._data_store.put(output_hash, value)
        finished = datetime.now(UTC)
        run_id = f"run-{uuid.uuid4().hex}"
        # A write made inside a run is that run's child: nested ``run_path``,
        # ``parent_run_id`` (so ``children_of`` finds it) and the run's actor.
        parent_run_id = Tapestry.current_run_id()
        run_path = (
            f"/{run_id}"
            if parent_run_id is None
            else RunNesting.current().child(None, parent_run_id).run_path(run_id)
        )
        plane = ExecutionPlane.current()
        resolver = self._identity_resolver if plane is None else plane.identity_resolver
        row = KnotLineage(
            run_id=run_id,
            knot_id=identity,
            knot_class=f"{Parameter.__module__}.{Parameter.__qualname__}",
            knot_config_hash=ContentHasher.hash(config.model_dump(mode="json")),
            output_hash=output_hash,
            value_stored=stored,
            outcome="ok",
            error_record_id=None,
            skip_reason=None,
            dispatcher=type(self).__name__,
            started_at=started,
            finished_at=finished,
            extra={"error_policy": str(config.error_policy)},
        )
        await self._history.record_run(
            RunResult(
                run_id=run_id,
                run_path=run_path,
                terminals_requested=[identity],
                # As the engine reports it (PIR-904): the hash, and the value
                # read through the store it was put in.
                outputs=RunOutputs(
                    hashes={identity: output_hash},
                    held={} if stored else {identity: value},
                    store=self._data_store,
                ),
                lineage=[row],
                started_at=started,
                finished_at=finished,
                dispatcher=type(self).__name__,
                parent_run_id=parent_run_id,
                parent_knot_id=None,
                actor=resolver.resolve(),
                trigger=None,
            )
        )
        return identity

    async def get(self, *, namespace: str, key: str) -> Any | None:
        """Return the current value under ``(namespace, key)``, or ``None``.

        "Current" is the newest recorded write —
        ``RunHistory.query_latest_lineage_by_knot_id`` — not the last one this
        process happened to make; a durable, shared ``history``/``data_store``
        sees writes from any process.

        ``None`` means *absent*: nothing was ever written under the key, or the
        newest write was a :meth:`delete` tombstone, or the recorded run did not
        succeed.  A lineage row that names an ``output_hash`` the value plane can
        no longer produce is **not** absence — it is a store that lost a value it
        recorded — so the backend's ``KeyError`` propagates
        (``pirn.exceptions.value_evicted_error.ValueEvictedError`` when a bounded
        backend dropped it under its own ceiling, a plain ``KeyError`` when the
        row and the value plane disagree).  It used to be swallowed into
        ``None``, which made data loss read exactly like "never written"
        (PIR-873); a caller that genuinely wants to treat both alike catches
        ``KeyError`` itself, and says so where it does.

        Returns:
            The value, or ``None`` when the key is absent.

        Raises:
            KeyError: If the newest recorded write names a hash the value plane
                cannot produce.  ``ValueEvictedError`` (a ``KeyError``) when the
                backend dropped it deliberately.
        """
        identity = self.identity(namespace, key)
        row = await self._history.query_latest_lineage_by_knot_id(identity)
        if row is None or row.outcome != "ok" or row.output_hash is None:
            return None
        value = await self._data_store.get(row.output_hash)
        return None if value == type(self)._tombstone else value

    async def latest_output_hash(self, *, namespace: str, key: str) -> str | None:
        """Return the content hash of the current value under ``(namespace, key)``.

        For a caller that wants to know "did the value change" without
        fetching it — compare a candidate's own
        ``pirn.core.content_hasher.ContentHasher.hash(candidate)`` against this. ``None``
        when the key was never written or its outcome was not ``"ok"``; a
        tombstone still has a real hash (of :attr:`_tombstone`), same as any
        other value — a caller checking for "was this deleted" should use
        :meth:`get` instead.
        """
        identity = self.identity(namespace, key)
        row = await self._history.query_latest_lineage_by_knot_id(identity)
        if row is None or row.outcome != "ok":
            return None
        return row.output_hash

    async def delete(self, *, namespace: str, key: str) -> None:
        """Write a tombstone for ``(namespace, key)`` — :meth:`get` reads it as absent.

        Deleting an already-absent key is a no-op write (a tombstone over a
        tombstone) — cheap, and harmless since :meth:`get` treats both the
        same.
        """
        await self.put(namespace=namespace, key=key, value=type(self)._tombstone)
