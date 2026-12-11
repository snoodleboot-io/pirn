"""Tests for PendingRegistrations, the holder of a store's background writes."""

from __future__ import annotations

import asyncio
import unittest

from pirn.backends.base.pending_registrations import PendingRegistrations
from pirn.exceptions.knot_registration_error import KnotRegistrationError


class _Write:
    """A background write that succeeds, fails, or waits until released."""

    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.release = asyncio.Event()
        self.release.set()
        self.finished = False

    async def run(self) -> None:
        await self.release.wait()
        if self.error is not None:
            raise self.error
        self.finished = True


class TestPendingRegistrations(unittest.IsolatedAsyncioTestCase):
    async def test_drain_with_nothing_scheduled_is_a_no_op(self) -> None:
        await PendingRegistrations("S").drain()

    def test_schedule_outside_a_running_loop_raises(self) -> None:
        pending = PendingRegistrations("S")
        write = _Write().run()
        try:
            with self.assertRaises(RuntimeError):
                pending.schedule("k1", write)
        finally:
            write.close()

    async def test_drain_waits_for_a_running_write(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        write = _Write()
        write.release.clear()
        pending.schedule("k1", write.run())
        asyncio.get_running_loop().call_soon(write.release.set)

        # Act
        await pending.drain()

        # Assert
        self.assertTrue(write.finished)
        self.assertEqual(pending.count, 0)

    async def test_a_clean_write_is_dropped_once_it_finishes(self) -> None:
        pending = PendingRegistrations("S")
        pending.schedule("k1", _Write().run())
        self.assertEqual(pending.count, 1)
        for _ in range(3):
            await asyncio.sleep(0)
        self.assertEqual(pending.count, 0)

    async def test_a_failed_write_is_logged_and_kept_until_drained(self) -> None:
        pending = PendingRegistrations("S")
        with self.assertLogs("pirn.backends.base.pending_registrations", "ERROR") as logs:
            pending.schedule("k1", _Write(OSError("boom")).run())
            for _ in range(3):
                await asyncio.sleep(0)
        self.assertIn("'k1'", logs.output[0])
        self.assertEqual(pending.count, 1)
        with self.assertRaises(KnotRegistrationError):
            await pending.drain()
        self.assertEqual(pending.count, 0)

    async def test_drain_reports_every_failure_in_scheduling_order(self) -> None:
        # Arrange
        first = OSError("first")
        second = OSError("second")
        pending = PendingRegistrations("S")
        pending.schedule("a", _Write(first).run())
        pending.schedule("ok", _Write().run())
        pending.schedule("b", _Write(second).run())

        # Act
        with self.assertRaises(KnotRegistrationError) as raised:
            await pending.drain()

        # Assert
        self.assertEqual(raised.exception.knot_ids, ["a", "b"])
        self.assertEqual(raised.exception.failures, [first, second])
        self.assertIs(raised.exception.__cause__, first)

    async def test_a_cancelled_write_is_not_a_failure(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        write = _Write()
        write.release.clear()
        before = asyncio.all_tasks()
        pending.schedule("k1", write.run())
        (task,) = asyncio.all_tasks() - before
        task.cancel()

        # Act: must not raise
        await pending.drain()

        # Assert
        self.assertFalse(write.finished)
