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
from pirn.backends.valkey.lazy_client import LazyClient
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.duplicate_knot_error import DuplicateKnotError

if TYPE_CHECKING:
    from glide import GlideClient, GlideClientConfiguration

    from pirn.core.knot import Knot


class ValKeyStore(TapestryStore, SubscribableStore):
    """TapestryStore backed by ValKey.

    Live knot references are kept in-process; ValKey holds a sorted set
    of knot ids and a hash per knot. Cross-process queries read the
    snapshot without touching live Python objects.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    _ids_key = "pirn:tapestry:ids"
    _knot_key_prefix = "pirn:tapestry:knot:"
    _registrations_channel = "pirn:tapestry:registrations"

    def __init__(
        self,
        *,
        client: GlideClient | None = None,
        config: GlideClientConfiguration | None = None,
    ) -> None:
        """Initialise the store.

        Args:
            client: An existing ``GlideClient`` instance to reuse.  Suitable
                for tests or when sharing a client across components.
            config: A ``GlideClientConfiguration`` used to create a client
                lazily on first use.  Mutually exclusive with ``client``.

        Raises:
            TypeError: If neither ``client`` nor ``config`` is provided.
        """
        self._client = LazyClient(client=client, config=config)
        self._live: dict[str, Knot] = {}
        self._pending_registrations = PendingRegistrations("ValKeyStore")
        self._subscribers: dict[int, Callable[[Any], None]] = {}
        self._next_token: int = 0
        self._listener_task: asyncio.Task[None] | None = None

    async def aregister(self, knot: Knot) -> None:
        """Async variant of :meth:`register`.

        Persists the knot metadata to ValKey and, if any subscribers are
        active, publishes the knot id to the registrations pub/sub channel.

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

        client = await self._client.get()
        config_json = knot.config.model_dump_json()
        parents_json = json.dumps({name: parent.knot_id for name, parent in knot.parents.items()})
        knot_class = f"{type(knot).__module__}.{type(knot).__qualname__}"
        knot_key = f"{self._knot_key_prefix}{knot.knot_id}"

        await client.hset(
            knot_key,
            {
                "knot_class": knot_class,
                "config_json": config_json,
                "parents_json": parents_json,
            },
        )
        await client.sadd(self._ids_key, [knot.knot_id])
        if self._subscribers:
            # Stamped here, in the registering context: delivery happens
            # on the pub/sub connection, which cannot read it (PIR-815).
            notice = KnotRegistrationNotice.for_current_run(knot.knot_id)
            await client.publish(self._registrations_channel, notice.encode())

    def register(self, knot: Knot) -> None:
        """Register a knot, dispatching to the async path appropriately.

        If no event loop is running the registration is executed synchronously
        via ``asyncio.run``.  If a loop is already running the in-process dict
        is updated immediately and the ValKey write is scheduled as a
        background task.  The store holds that task until :meth:`close`,
        which raises if the write failed; the failure is also logged as soon
        as it happens.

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
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            asyncio.run(self.aregister(knot))
            return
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

        Returns:
            A frozen ``TapestrySnapshot``.
        """
        return TapestrySnapshot(knot_ids=list(self._live.keys()))

    def subscribe(self, callback: Callable[[Any], None]) -> object:
        """Register a callback invoked whenever a new knot is registered.

        Starts the background ``_listen_loop`` task if it is not already
        running.  The loop creates a dedicated pub/sub client subscribed to
        the registrations channel.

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

    def _on_message(self, msg: Any, ctx: Any) -> None:
        """Pub/sub callback invoked for each message on the registrations channel.

        Decodes the notice from the message, looks up the knot from the
        in-process dict, and dispatches to all subscribers.  Exceptions
        raised by callbacks are logged and suppressed.

        Dispatch runs under the *registering* run's identity, recovered
        from the payload, not under whatever context this pub/sub
        connection happens to hold.  Without that, a run-scoped
        subscriber cannot tell whose registration this is (PIR-815).

        Args:
            msg: The pub/sub message object received from glide.  Its
                payload is an encoded ``KnotRegistrationNotice``; a bare
                knot id from an older publisher is accepted and treated
                as unattributed.
            ctx: Opaque context object passed through by glide (unused).
        """
        payload = msg.message.decode() if isinstance(msg.message, bytes) else msg.message
        notice = KnotRegistrationNotice.decode(payload)
        knot = self._live.get(notice.knot_id)
        if knot is None:
            return
        with notice.run_scope():
            for cb in list(self._subscribers.values()):
                try:
                    cb(knot)
                except Exception:
                    ValKeyStore._logger.warning(
                        "ValKeyStore: subscriber callback raised an exception for knot %r",
                        notice.knot_id,
                        exc_info=True,
                    )

    async def _listen_loop(self) -> None:
        """Hold a dedicated pub/sub connection until all subscribers cancel.

        Creates a new ``GlideClient`` configured with a pub/sub subscription
        to the registrations channel.  Does nothing for an injected client,
        which carries no config to derive the subscription connection from.
        """
        base_config = self._client.config
        if base_config is None:
            return
        glide = OptionalDependency.require("glide", extra="valkey")
        config_class: type[GlideClientConfiguration] = glide.GlideClientConfiguration

        # valkey-glide >= 2 nests the pub/sub types on the configuration class;
        # the ``glide.config`` module this used to import from no longer exists,
        # so the listener silently never started.
        subscriptions = config_class.PubSubSubscriptions(
            channels_and_patterns={
                config_class.PubSubChannelModes.Exact: {self._registrations_channel}
            },
            callback=self._on_message,
            context=None,
        )
        config = config_class(
            base_config.addresses,
            pubsub_subscriptions=subscriptions,
        )
        sub_client: GlideClient = await glide.GlideClient.create(config)
        try:
            while self._subscribers:
                await asyncio.sleep(0.05)
        finally:
            # The subscription client is closed either way, but the
            # listener's cancellation propagates rather than being absorbed
            # here, so the task completes as cancelled (PIR-849).  ``close``
            # below is the one place that absorbs it: there the cancel is its
            # own.
            await sub_client.close()

    async def close(self, *, drain_timeout: float | None = 30.0) -> None:
        """Finish pending registrations, cancel the listener, and close the client.

        Background registrations scheduled by :meth:`register` are awaited
        first, for at most ``drain_timeout`` seconds; any still running then
        are cancelled and reported.  The listener and client are released whether
        or not one of them failed, and also if this is cancelled, in which
        case the writes keep running and a later ``close()`` reports them.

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
            if self._listener_task is not None and not self._listener_task.done():
                self._listener_task.cancel()
                try:
                    await self._listener_task
                except asyncio.CancelledError:
                    pass
                self._listener_task = None
            await self._client.close()
