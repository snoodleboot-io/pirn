"""Unit tests for ValKeyEmitter."""

from __future__ import annotations

import unittest
from unittest.mock import AsyncMock, MagicMock

from pirn.emitters.valkey_emitter import ValKeyEmitter
from tests.unit.emitters.emitter_records import EmitterRecords


def _make_client() -> MagicMock:
    client = MagicMock()
    client.publish = AsyncMock()
    client.close = AsyncMock()
    return client


class TestValKeyEmitterConstruction(unittest.TestCase):
    def test_requires_client_or_config(self) -> None:
        with self.assertRaisesRegex(TypeError, "client"):
            ValKeyEmitter()

    def test_accepts_client(self) -> None:
        emitter = ValKeyEmitter(client=_make_client())
        self.assertIsNotNone(emitter)

    def test_accepts_config(self) -> None:
        emitter = ValKeyEmitter(config=MagicMock())
        self.assertIsNotNone(emitter)

    def test_default_channels(self) -> None:
        emitter = ValKeyEmitter(client=_make_client())
        self.assertEqual(emitter._channel_status, "pirn:status")
        self.assertEqual(emitter._channel_lineage, "pirn:lineage")
        self.assertEqual(emitter._channel_result, "pirn:result")

    def test_custom_channels(self) -> None:
        emitter = ValKeyEmitter(
            client=_make_client(),
            channel_status="s",
            channel_lineage="l",
            channel_result="r",
        )
        self.assertEqual(emitter._channel_status, "s")


class TestValKeyEmitterEvents(unittest.IsolatedAsyncioTestCase):
    async def test_on_status_publishes(self) -> None:
        client = _make_client()
        emitter = ValKeyEmitter(client=client)
        event = EmitterRecords.status_event()
        await emitter.on_status(event)
        client.publish.assert_called_once_with("pirn:status", event.model_dump_json())

    async def test_on_lineage_publishes(self) -> None:
        client = _make_client()
        emitter = ValKeyEmitter(client=client)
        record = EmitterRecords.lineage()
        await emitter.on_lineage(record)
        client.publish.assert_called_once_with("pirn:lineage", record.model_dump_json())

    async def test_on_run_result_publishes(self) -> None:
        client = _make_client()
        emitter = ValKeyEmitter(client=client)
        result = EmitterRecords.run_result()
        await emitter.on_run_result(result)
        client.publish.assert_called_once_with("pirn:result", result.model_dump_json())

    async def test_close_closes_client(self) -> None:
        client = _make_client()
        emitter = ValKeyEmitter(client=client)
        await emitter.close()
        client.close.assert_called_once()

    async def test_close_with_no_client_is_noop(self) -> None:
        emitter = ValKeyEmitter(config=MagicMock())
        await emitter.close()  # no exception
