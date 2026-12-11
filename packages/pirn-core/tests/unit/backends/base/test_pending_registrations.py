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


class _Loader:
    """Schedules a write that never finishes, from inside ``asyncio.run``."""

    def __init__(self, pending: PendingRegistrations) -> None:
        self.pending = pending

    async def schedule_and_leave(self) -> None:
        write = _Write()
        write.release.clear()
        self.pending.schedule("k1", write.run())
        await asyncio.sleep(0)


class TestPendingRegistrations(unittest.IsolatedAsyncioTestCase):
    _logger_name = "pirn.backends.base.pending_registrations"

    async def test_drain_with_nothing_scheduled_is_a_no_op(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")

        # Act / Assert: must not raise
        await pending.drain()

    def test_schedule_outside_a_running_loop_raises(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        write = _Write().run()

        # Act / Assert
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
        # Arrange
        pending = PendingRegistrations("S")
        pending.schedule("k1", _Write().run())
        self.assertEqual(pending.count, 1)

        # Act
        for _ in range(3):
            await asyncio.sleep(0)

        # Assert
        self.assertEqual(pending.count, 0)

    async def test_a_failed_write_is_logged_and_kept_until_drained(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")

        # Act
        with self.assertLogs(self._logger_name, "ERROR") as logs:
            pending.schedule("k1", _Write(OSError("boom")).run())
            for _ in range(3):
                await asyncio.sleep(0)

        # Assert
        self.assertIn("'k1'", logs.output[0])
        self.assertEqual(pending.count, 1)
        with self.assertRaises(KnotRegistrationError):
            await pending.drain()
        self.assertEqual(pending.count, 0)

    async def test_a_write_failing_while_drain_waits_is_logged_with_its_knot_id(self) -> None:
        # Arrange: drain() has the task in hand when it fails.
        pending = PendingRegistrations("S")
        write = _Write(OSError("boom"))
        write.release.clear()
        pending.schedule("k1", write.run())
        asyncio.get_running_loop().call_soon(write.release.set)

        # Act
        with (
            self.assertLogs(self._logger_name, "ERROR") as logs,
            self.assertRaises(KnotRegistrationError),
        ):
            await pending.drain()

        # Assert
        self.assertIn("'k1'", logs.output[0])
        self.assertNotIn("None", logs.output[0])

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

    async def test_a_cancelled_write_is_logged_and_not_raised(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        write = _Write()
        write.release.clear()
        before = asyncio.all_tasks()
        pending.schedule("k1", write.run())
        (task,) = asyncio.all_tasks() - before

        # Act
        with self.assertLogs(self._logger_name, "WARNING") as logs:
            task.cancel()
            await pending.drain()

        # Assert
        self.assertIn("'k1'", logs.output[0])
        self.assertIn("cancelled", logs.output[0])
        self.assertFalse(write.finished)

    async def test_drain_times_out_cancels_and_reports_the_unfinished_write(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        write = _Write()
        write.release.clear()
        pending.schedule("k1", write.run())

        # Act
        with self.assertRaises(KnotRegistrationError) as raised:
            await pending.drain(timeout=0.05)

        # Assert
        self.assertEqual(raised.exception.unfinished_knot_ids, ["k1"])
        self.assertEqual(raised.exception.knot_ids, [])
        self.assertIn("did not finish", str(raised.exception))
        self.assertEqual(pending.count, 0)
        self.assertFalse(write.finished)

    async def test_cancelling_drain_leaves_the_writes_running_and_held(self) -> None:
        # Arrange: the common trigger is ``wait_for(store.close(), n)``.
        pending = PendingRegistrations("S")
        write = _Write(OSError("late failure"))
        write.release.clear()
        pending.schedule("k1", write.run())
        drain = asyncio.create_task(pending.drain())
        await asyncio.sleep(0)

        # Act
        drain.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await drain

        # Assert: still held, and its failure still reaches the next drain.
        self.assertEqual(pending.count, 1)
        write.release.set()
        with self.assertRaises(KnotRegistrationError) as raised:
            await pending.drain()
        self.assertEqual(raised.exception.knot_ids, ["k1"])

    async def test_a_write_scheduled_while_drain_waits_is_drained_too(self) -> None:
        # Arrange
        pending = PendingRegistrations("S")
        first = _Write()
        first.release.clear()
        pending.schedule("a", first.run())
        loop = asyncio.get_running_loop()
        loop.call_soon(pending.schedule, "b", _Write(OSError("boom")).run())
        loop.call_soon(loop.call_soon, first.release.set)

        # Act
        with self.assertRaises(KnotRegistrationError) as raised:
            await pending.drain()

        # Assert
        self.assertTrue(first.finished)
        self.assertEqual(raised.exception.knot_ids, ["b"])
        self.assertEqual(pending.count, 0)


class TestPendingRegistrationsAcrossLoops(unittest.TestCase):
    _logger_name = "pirn.backends.base.pending_registrations"

    def test_loop_shutdown_cancelling_a_write_is_logged(self) -> None:
        # Arrange: asyncio.run cancels every task still pending on exit.
        pending = PendingRegistrations("S")

        # Act
        with self.assertLogs(self._logger_name, "WARNING") as logs:
            asyncio.run(_Loader(pending).schedule_and_leave())

        # Assert
        self.assertIn("'k1'", logs.output[0])
        self.assertEqual(pending.count, 0)

    def test_a_write_on_another_loop_is_reported_not_awaited(self) -> None:
        # Arrange: scheduled on one loop, left running there, drained on another.
        pending = PendingRegistrations("S")
        other = asyncio.new_event_loop()
        try:
            other.run_until_complete(_Loader(pending).schedule_and_leave())

            # Act
            with self.assertRaises(KnotRegistrationError) as raised:
                asyncio.run(pending.drain())

            # Assert
            self.assertEqual(raised.exception.unfinished_knot_ids, ["k1"])
        finally:
            for task in asyncio.all_tasks(other):
                task.cancel()
            with self.assertLogs(self._logger_name, "WARNING"):
                other.run_until_complete(asyncio.sleep(0))
            other.close()
