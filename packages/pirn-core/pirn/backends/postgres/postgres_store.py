from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, ClassVar

from pirn.backends.base.knot_registration_notice import KnotRegistrationNotice
from pirn.backends.base.pending_registrations import PendingRegistrations
from pirn.backends.base.subscribable_store import SubscribableStore
from pirn.backends.base.tapestry_snapshot import TapestrySnapshot
from pirn.backends.base.tapestry_store import TapestryStore
from pirn.backends.postgres.lazy_pool import LazyPool
from pirn.exceptions.duplicate_knot_error import DuplicateKnotError

if TYPE_CHECKING:
    from pirn.core.knot import Knot


class PostgresStore(TapestryStore, SubscribableStore):
    """TapestryStore backed by PostgreSQL via asyncpg.

    Implements SubscribableStore via Postgres LISTEN/NOTIFY: aregister
    sends NOTIFY pirn_knots after each INSERT, and subscribe spawns a
    background task that holds a dedicated connection in LISTEN mode and
    dispatches to registered callbacks.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    _schema_version_ddl = """
        CREATE TABLE IF NOT EXISTS pirn_schema_version (
            component TEXT PRIMARY KEY,
            version INTEGER NOT NULL
        );
    """
    _store_ddl = """
        CREATE TABLE IF NOT EXISTS knots (
            knot_id TEXT PRIMARY KEY,
            knot_class TEXT NOT NULL,
            config_json JSONB NOT NULL,
            parents_json JSONB NOT NULL,
            registered_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        );
        CREATE INDEX IF NOT EXISTS idx_knots_class ON knots(knot_class);
    """
    _schema_version = 1

    def __init__(self, *, pool: Any = None, dsn: str | None = None) -> None:
        """Initialise the store.

        Args:
            pool: An existing ``asyncpg`` connection pool to reuse.  Suitable
                for tests or when sharing a pool across multiple components.
            dsn: PostgreSQL connection string used to create a pool lazily on
                first use.  Mutually exclusive with ``pool``.

        Raises:
            TypeError: If neither ``pool`` nor ``dsn`` is provided.
        """
        self._pool = LazyPool(pool=pool, dsn=dsn)
        self._live: dict[str, Knot] = {}
        self._pending_registrations = PendingRegistrations("PostgresStore")
        self._initialized = False
        self._init_lock: asyncio.Lock = asyncio.Lock()
        self._subscribers: dict[int, Callable[[Any], None]] = {}
        self._next_token: int = 0
        self._listener_task: asyncio.Task[None] | None = None

    async def _ensure_init(self) -> None:
        """Create schema tables and apply pending migrations on first call.

        Uses a double-checked lock so concurrent callers don't race to
        create the tables.
        """
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            pool = await self._pool.get()
            async with pool.acquire() as conn:
                await conn.execute(self._schema_version_ddl)
                await conn.execute(self._store_ddl)
                await self._apply_migrations(conn)
            self._initialized = True

    async def _apply_migrations(self, conn: Any) -> None:
        """Apply any pending schema migrations within an open connection.

        Reads the current schema version from ``pirn_schema_version`` and
        runs incremental migration steps up to ``_schema_version``.

        Args:
            conn: An open ``asyncpg`` connection (within an acquired pool
                connection context).
        """
        row = await conn.fetchrow(
            "SELECT version FROM pirn_schema_version WHERE component = $1", "store"
        )
        current = row["version"] if row else 0
        for _v in range(current, self._schema_version):
            pass  # future: _migrate_v_to_{v+1}(conn)
        await conn.execute(
            """INSERT INTO pirn_schema_version (component, version)
               VALUES ($1, $2)
               ON CONFLICT (component) DO UPDATE SET version = EXCLUDED.version""",
            "store",
            self._schema_version,
        )

    async def aregister(self, knot: Knot) -> None:
        """Async variant of :meth:`register`.

        Persists the knot to PostgreSQL and, if any subscribers are active,
        sends a ``NOTIFY pirn_knots`` event with the knot id as the payload.

        Args:
            knot: The knot to register.

        Raises:
            DuplicateKnotError: If a different ``Knot`` instance with the same
                ``knot_id`` is already registered.
        """
        existing = self._live.get(knot.knot_id)
        if existing is not None and existing is not knot:
            raise DuplicateKnotError(
                f"knot id {knot.knot_id!r} already registered with a different instance"
            )
        self._live[knot.knot_id] = knot

        await self._ensure_init()
        config_json = knot.config.model_dump_json()
        parents_json = json.dumps({name: parent.knot_id for name, parent in knot.parents.items()})
        knot_class = f"{type(knot).__module__}.{type(knot).__qualname__}"

        pool = await self._pool.get()
        async with pool.acquire() as conn:
            await conn.execute(
                """INSERT INTO knots
                   (knot_id, knot_class, config_json, parents_json)
                   VALUES ($1, $2, $3::jsonb, $4::jsonb)
                   ON CONFLICT (knot_id) DO UPDATE SET
                     knot_class = EXCLUDED.knot_class,
                     config_json = EXCLUDED.config_json,
                     parents_json = EXCLUDED.parents_json,
                     registered_at = NOW()""",
                knot.knot_id,
                knot_class,
                config_json,
                parents_json,
            )
            if self._subscribers:
                # Stamped here, in the registering context: delivery
                # happens on the LISTEN task, which cannot read it
                # (PIR-815).
                notice = KnotRegistrationNotice.for_current_run(knot.knot_id)
                await conn.execute("SELECT pg_notify('pirn_knots', $1)", notice.encode())

    def register(self, knot: Knot) -> None:
        """Register a knot, dispatching to the async path appropriately.

        If no event loop is running the registration is executed
        synchronously via ``asyncio.run``.  If a loop is already running
        the knot is added to the in-process dict immediately and the database
        write is scheduled as a background task.  The store holds that task
        until :meth:`close`, which raises if the write failed; the failure is
        also logged as soon as it happens.

        Args:
            knot: The knot to register.

        Raises:
            DuplicateKnotError: If a different ``Knot`` instance with the same
                ``knot_id`` is already registered.  Checked here, before
                anything is scheduled, so the caller sees it on either path.
        """
        existing = self._live.get(knot.knot_id)
        if existing is not None and existing is not knot:
            raise DuplicateKnotError(
                f"knot id {knot.knot_id!r} already registered with a different instance"
            )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(self.aregister(knot))
            return
        self._live[knot.knot_id] = knot
        self._pending_registrations.schedule(knot.knot_id, self.aregister(knot))

    def get(self, knot_id: str) -> Knot | None:
        """Return the in-process ``Knot`` for ``knot_id``, or ``None``.

        Args:
            knot_id: Identifier of the knot to retrieve.

        Returns:
            The registered ``Knot`` instance, or ``None`` if not found.
        """
        return self._live.get(knot_id)

    def all(self) -> list[Knot]:
        """Return all registered knots held in memory.

        Returns:
            List of ``Knot`` instances in insertion order.
        """
        return list(self._live.values())

    def snapshot(self) -> TapestrySnapshot:
        """Return a snapshot of currently registered knot ids.

        Reads from the in-process dict; consistent with registrations that
        have completed (including background ``aregister`` tasks).

        Returns:
            A frozen ``TapestrySnapshot``.
        """
        return TapestrySnapshot(knot_ids=list(self._live.keys()))

    def subscribe(self, callback: Callable[[Any], None]) -> object:
        """Register a callback invoked whenever a new knot is registered.

        Starts the background ``_listen_loop`` task if it is not already
        running.  The loop holds a dedicated Postgres connection in LISTEN
        mode and dispatches to all registered callbacks on each NOTIFY.

        Args:
            callback: Callable that accepts a single ``Knot`` argument.

        Returns:
            An opaque integer token for use with :meth:`unsubscribe`.
        """
        token = self._next_token
        self._next_token += 1
        self._subscribers[token] = callback
        if self._listener_task is None or self._listener_task.done():
            self._listener_task = asyncio.ensure_future(self._listen_loop())
        return token

    def unsubscribe(self, token: object) -> None:
        """Cancel a subscription.

        If the last subscriber is removed the background listen task is
        cancelled.

        Args:
            token: The token returned by :meth:`subscribe`.
        """
        # Tokens this store issues are ints; any other object was never a
        # subscription here and is ignored like an already-cancelled one.
        if isinstance(token, int):
            self._subscribers.pop(token, None)
        if not self._subscribers and self._listener_task is not None:
            self._listener_task.cancel()
            self._listener_task = None

    def _on_notify(self, conn: Any, pid: int, channel: str, payload: str) -> None:
        """asyncpg LISTEN callback invoked for each ``pirn_knots`` notification.

        Looks up the knot from the in-process dict and dispatches to all
        subscribers.  Exceptions raised by callbacks are logged and suppressed
        so one bad subscriber does not break the rest.

        Dispatch runs under the *registering* run's identity, recovered
        from the payload, not under whatever context this background task
        happens to hold.  Without that, a run-scoped subscriber cannot
        tell whose registration this is (PIR-815).

        Args:
            conn: The asyncpg connection that received the notification.
            pid: The backend process id that sent the notification.
            channel: The channel name (always ``"pirn_knots"``).
            payload: The encoded ``KnotRegistrationNotice`` sent with the
                NOTIFY.  A bare knot id from an older publisher is
                accepted and treated as unattributed.
        """
        notice = KnotRegistrationNotice.decode(payload)
        knot = self._live.get(notice.knot_id)
        if knot is None:
            return
        with notice.run_scope():
            for cb in list(self._subscribers.values()):
                try:
                    cb(knot)
                except Exception:
                    PostgresStore._logger.warning(
                        "PostgresStore: subscriber callback raised an exception for knot %r",
                        notice.knot_id,
                        exc_info=True,
                    )

    async def _listen_loop(self) -> None:
        """Hold a dedicated connection in LISTEN mode until all subscribers cancel.

        Registers :meth:`_on_notify` as the asyncpg listener for the
        ``pirn_knots`` channel.  The loop polls until
        ``self._subscribers`` is empty or the task is cancelled.
        """
        pool = await self._pool.get()
        async with pool.acquire() as conn:
            await conn.add_listener("pirn_knots", self._on_notify)
            try:
                while self._subscribers:
                    await asyncio.sleep(0.05)
            finally:
                # The listener's cancellation is not absorbed here: the
                # connection is handed back and the ``CancelledError`` reaches
                # the task, so ``task.cancel()`` followed by an await of it
                # sees a cancelled task rather than one that returned
                # normally (PIR-849).
                await conn.remove_listener("pirn_knots", self._on_notify)

    async def close(self, *, drain_timeout: float | None = 30.0) -> None:
        """Finish pending registrations, cancel the listener and close the pool.

        Background registrations scheduled by :meth:`register` are awaited
        first, for at most ``drain_timeout`` seconds; any still running then
        are cancelled and reported.  The listener and pool are released whether
        or not one of them failed, and also if this is cancelled, in which
        case the writes keep running and a later ``close()`` reports them.

        Safe to call multiple times; subsequent calls are no-ops because
        ``_pool.close()`` only acts when the pool was created internally
        (i.e. from a DSN).

        Args:
            drain_timeout: Seconds to wait for pending registrations, or
                ``None`` to wait as long as they take.

        Raises:
            KnotRegistrationError: If a background registration failed, did
                not finish within ``drain_timeout``, or was scheduled on
                another event loop and had not finished.
        """
        try:
            await self._pending_registrations.drain(drain_timeout)
        finally:
            if self._listener_task is not None:
                self._listener_task.cancel()
                self._listener_task = None
            await self._pool.close()
