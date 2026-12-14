"""Tests for ValKeyStore (TapestryStore + SubscribableStore)."""

from __future__ import annotations

import asyncio
import sys
import unittest
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

from pirn.backends.base.knot_registration_notice import KnotRegistrationNotice
from pirn.backends.base.subscribable_store import SubscribableStore
from pirn.backends.base.tapestry_snapshot import TapestrySnapshot
from pirn.backends.base.tapestry_store import TapestryStore
from pirn.backends.valkey.valkey_store import ValKeyStore
from pirn.core.run_context_vars import RunContextVars
from pirn.engine.run_scoped_subscriber import RunScopedSubscriber
from pirn.exceptions.knot_registration_error import KnotRegistrationError
from pirn.tapestry import Tapestry


def _make_knot(knot_id: str) -> MagicMock:
    knot = MagicMock()
    knot.knot_id = knot_id
    knot.config = MagicMock()
    knot.config.model_dump_json = MagicMock(return_value="{}")
    knot.parents = {}
    return knot


def _make_mock_client() -> AsyncMock:
    client = AsyncMock()
    client.hset = AsyncMock()
    client.sadd = AsyncMock()
    client.publish = AsyncMock()
    return client


class TestValKeyStoreConstruction(unittest.TestCase):
    def test_requires_client_or_config(self) -> None:
        with self.assertRaises(TypeError):
            ValKeyStore()

    def test_accepts_injected_client(self) -> None:
        client = AsyncMock()
        store = ValKeyStore(client=client)
        self.assertIsNotNone(store)


class TestValKeyStoreLiveOperations(unittest.TestCase):
    """get / all / snapshot use in-process live dict — no network calls."""

    def setUp(self) -> None:
        self.client = _make_mock_client()
        self.store = ValKeyStore(client=self.client)

    def test_get_returns_none_for_missing(self) -> None:
        self.assertIsNone(self.store.get("missing"))

    def test_all_empty_initially(self) -> None:
        self.assertEqual(self.store.all(), [])

    def test_snapshot_empty_initially(self) -> None:
        snap = self.store.snapshot()
        self.assertIsInstance(snap, TapestrySnapshot)
        self.assertEqual(snap.knot_ids, [])

    def test_register_same_id_different_instance_raises(self) -> None:
        k1 = _make_knot("k1")
        k2 = _make_knot("k1")
        # Inject into live dict directly to avoid needing running loop
        self.store._live["k1"] = k1
        with self.assertRaises(ValueError):
            self.store.register(k2)


class TestValKeyStoreAsyncRegister(unittest.IsolatedAsyncioTestCase):
    """aregister() pushes knot metadata to ValKey."""

    async def test_aregister_calls_hset_and_sadd(self) -> None:
        client = _make_mock_client()
        store = ValKeyStore(client=client)
        knot = _make_knot("k1")
        await store.aregister(knot)
        client.hset.assert_called_once()
        client.sadd.assert_called_once()

    async def test_aregister_idempotent_for_same_instance(self) -> None:
        client = _make_mock_client()
        store = ValKeyStore(client=client)
        knot = _make_knot("k1")
        await store.aregister(knot)
        await store.aregister(knot)  # must not raise
        # hset called twice (re-registration updates metadata)
        self.assertEqual(client.hset.call_count, 2)

    async def test_aregister_different_instance_raises(self) -> None:
        client = _make_mock_client()
        store = ValKeyStore(client=client)
        k1 = _make_knot("k1")
        k2 = _make_knot("k1")
        await store.aregister(k1)
        with self.assertRaises(ValueError):
            await store.aregister(k2)

    async def test_get_and_all_reflect_registered_knot(self) -> None:
        client = _make_mock_client()
        store = ValKeyStore(client=client)
        knot = _make_knot("k1")
        await store.aregister(knot)
        self.assertIs(store.get("k1"), knot)
        self.assertIn(knot, store.all())

    async def test_snapshot_reflects_live_dict(self) -> None:
        client = _make_mock_client()
        store = ValKeyStore(client=client)
        knot = _make_knot("k1")
        await store.aregister(knot)
        snap = store.snapshot()
        self.assertIn("k1", snap.knot_ids)


class TestValKeyStoreBackgroundRegister(unittest.IsolatedAsyncioTestCase):
    """``register()`` inside a running loop writes in the background.

    ``close()`` used to drain those writes with
    ``gather(..., return_exceptions=True)`` and discard the results, so a
    failed write vanished.
    """

    async def asyncSetUp(self) -> None:
        self.gate = asyncio.Event()

    async def _slow_write(self, *args: Any) -> None:
        await self.gate.wait()

    async def test_close_waits_for_a_background_write(self) -> None:
        # Arrange
        client = _make_mock_client()
        client.hset.side_effect = self._slow_write
        store = ValKeyStore(client=client)
        store.register(_make_knot("k1"))
        asyncio.get_running_loop().call_soon(self.gate.set)

        # Act
        await store.close()

        # Assert
        client.sadd.assert_awaited_once()

    async def test_close_raises_a_failed_background_write(self) -> None:
        # Arrange
        cause = OSError("connection reset by peer")
        client = _make_mock_client()
        client.hset.side_effect = cause
        store = ValKeyStore(client=client)
        store.register(_make_knot("k1"))

        # Act
        with self.assertRaises(KnotRegistrationError) as raised:
            await store.close()

        # Assert
        self.assertEqual(raised.exception.knot_ids, ["k1"])
        self.assertIs(raised.exception.__cause__, cause)

    async def test_a_failed_background_write_is_logged_when_it_fails(self) -> None:
        # Arrange: the store's owner may never call close().
        client = _make_mock_client()
        client.hset.side_effect = OSError("connection reset")
        store = ValKeyStore(client=client)

        # Act
        with self.assertLogs("pirn.backends.base.pending_registrations", "ERROR") as logs:
            store.register(_make_knot("k1"))
            for _ in range(5):
                await asyncio.sleep(0)

        # Assert
        self.assertIn("ValKeyStore", logs.output[0])
        self.assertIn("'k1'", logs.output[0])
        with self.assertRaises(KnotRegistrationError):
            await store.close()


class TestValKeyStoreSubscription(unittest.IsolatedAsyncioTestCase):
    """subscribe / unsubscribe."""

    def setUp(self) -> None:
        self.client = _make_mock_client()
        self.store = ValKeyStore(client=self.client)

    async def test_subscribe_returns_token(self) -> None:
        token = self.store.subscribe(lambda k: None)
        self.assertIsNotNone(token)

    def test_unsubscribe_unknown_token_is_idempotent(self) -> None:
        self.store.unsubscribe(9999)

    async def test_unsubscribe_removes_callback(self) -> None:
        received: list = []
        token = self.store.subscribe(received.append)
        self.store.unsubscribe(token)
        self.assertNotIn(token, self.store._subscribers)


class TestValKeyStoreOnMessage(unittest.TestCase):
    """_on_message dispatches to subscribers when knot is in live dict."""

    def setUp(self) -> None:
        self.client = _make_mock_client()
        self.store = ValKeyStore(client=self.client)

    def test_on_message_calls_subscriber_for_known_knot(self) -> None:
        knot = _make_knot("k1")
        self.store._live["k1"] = knot
        received: list = []
        self.store._subscribers[0] = received.append

        msg = MagicMock()
        msg.message = b"k1"
        self.store._on_message(msg, None)
        self.assertEqual(received, [knot])

    def test_on_message_ignores_unknown_knot(self) -> None:
        received: list = []
        self.store._subscribers[0] = received.append

        msg = MagicMock()
        msg.message = b"unknown"
        self.store._on_message(msg, None)
        self.assertEqual(received, [])

    def test_on_message_subscriber_exception_does_not_propagate(self) -> None:
        knot = _make_knot("k1")
        self.store._live["k1"] = knot

        def _bad(k: Any) -> None:
            raise RuntimeError("boom")

        self.store._subscribers[0] = _bad

        msg = MagicMock()
        msg.message = b"k1"
        self.store._on_message(msg, None)  # must not raise


class TestValKeyStoreRunAttribution(unittest.IsolatedAsyncioTestCase):
    """Published messages carry the registering run, and delivery restores it.

    ``ValKeyStore`` delivers through a pub/sub callback on a dedicated
    connection, which never inherited the registering task's context, so
    PIR-808's ``RunScopedSubscriber`` saw no ambient run and fell
    through its ``None`` passthrough -- every extensible run on the
    tapestry got every other run's knots (PIR-815).
    """

    def setUp(self) -> None:
        self.client = _make_mock_client()
        self.store = ValKeyStore(client=self.client)

    async def _register_under_run(self, knot: Any, run_id: str | None) -> None:
        """Register ``knot`` with ``run_id`` as the ambient run, then leave."""
        token = RunContextVars.run_id.set(run_id)
        try:
            await self.store.aregister(knot)
        finally:
            RunContextVars.run_id.reset(token)

    def _published_payloads(self) -> list[str]:
        return [call.args[1] for call in self.client.publish.call_args_list]

    def _drain_messages(self) -> None:
        """Replay published payloads the way the pub/sub callback would.

        Deliberately called with no run in scope -- that is what the
        dedicated subscriber connection's context looks like.
        """
        self.assertIsNone(Tapestry.current_run_id())
        for payload in self._published_payloads():
            msg = MagicMock()
            msg.message = payload.encode()
            self.store._on_message(msg, None)
        self.client.publish.reset_mock()

    async def test_published_payload_carries_the_registering_run_id(self) -> None:
        self.store._subscribers[0] = lambda k: None
        await self._register_under_run(_make_knot("k1"), "run-a")

        payloads = self._published_payloads()
        self.assertEqual(len(payloads), 1)
        notice = KnotRegistrationNotice.decode(payloads[0])
        self.assertEqual(notice.knot_id, "k1")
        self.assertEqual(notice.run_id, "run-a")

    async def test_concurrent_runs_do_not_receive_each_others_knots(self) -> None:
        pending_a: list[Any] = []
        pending_b: list[Any] = []
        self.store._subscribers[0] = RunScopedSubscriber("run-a", pending_a)
        self.store._subscribers[1] = RunScopedSubscriber("run-b", pending_b)

        knot_a = _make_knot("k-a")
        knot_b = _make_knot("k-b")
        await self._register_under_run(knot_a, "run-a")
        await self._register_under_run(knot_b, "run-b")
        self._drain_messages()

        self.assertEqual(pending_a, [knot_a])
        self.assertEqual(pending_b, [knot_b])

    async def test_delivery_runs_under_the_registering_run(self) -> None:
        seen: list[str | None] = []
        self.store._subscribers[0] = lambda k: seen.append(Tapestry.current_run_id())
        await self._register_under_run(_make_knot("k1"), "run-a")
        self._drain_messages()

        self.assertEqual(seen, ["run-a"])

    async def test_registration_with_no_run_in_scope_still_broadcasts(self) -> None:
        pending_a: list[Any] = []
        pending_b: list[Any] = []
        self.store._subscribers[0] = RunScopedSubscriber("run-a", pending_a)
        self.store._subscribers[1] = RunScopedSubscriber("run-b", pending_b)

        knot = _make_knot("k1")
        await self._register_under_run(knot, None)
        self._drain_messages()

        self.assertEqual(pending_a, [knot])
        self.assertEqual(pending_b, [knot])

    def test_legacy_bare_knot_id_payload_still_broadcasts(self) -> None:
        """A publisher from before PIR-815 sends the bare knot id."""
        pending_a: list[Any] = []
        pending_b: list[Any] = []
        self.store._subscribers[0] = RunScopedSubscriber("run-a", pending_a)
        self.store._subscribers[1] = RunScopedSubscriber("run-b", pending_b)

        knot = _make_knot("k1")
        self.store._live["k1"] = knot
        msg = MagicMock()
        msg.message = b"k1"
        self.store._on_message(msg, None)

        self.assertEqual(pending_a, [knot])
        self.assertEqual(pending_b, [knot])


class TestValKeyStoreListenLoop(unittest.IsolatedAsyncioTestCase):
    """The pub/sub listener builds its subscription from the installed glide."""

    async def test_listener_subscribes_to_the_registrations_channel(self) -> None:
        # Arrange
        created: list[Any] = []

        class _Config:
            class PubSubChannelModes:
                Exact = "exact"

            class PubSubSubscriptions:
                def __init__(self, **kwargs: Any) -> None:
                    self.kwargs = kwargs

            def __init__(self, addresses: Any, pubsub_subscriptions: Any = None) -> None:
                self.addresses = addresses
                self.pubsub_subscriptions = pubsub_subscriptions

        sub_client = AsyncMock()

        async def _create(config: Any) -> AsyncMock:
            created.append(config)
            return sub_client

        glide_module = MagicMock(GlideClientConfiguration=_Config)
        glide_module.GlideClient.create = _create
        store = ValKeyStore(config=_Config(["addr"]))
        # Act — no subscribers, so the loop connects, sees none and closes.
        with patch.dict(sys.modules, {"glide": glide_module}):
            await store._listen_loop()
        # Assert
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0].addresses, ["addr"])
        self.assertEqual(
            created[0].pubsub_subscriptions.kwargs["channels_and_patterns"],
            {"exact": {ValKeyStore._registrations_channel}},
        )
        sub_client.close.assert_awaited_once()


class TestValKeyStoreInheritance(unittest.TestCase):
    def test_is_tapestry_store(self) -> None:
        client = AsyncMock()
        self.assertIsInstance(ValKeyStore(client=client), TapestryStore)

    def test_is_subscribable_store(self) -> None:
        client = AsyncMock()
        self.assertIsInstance(ValKeyStore(client=client), SubscribableStore)
