"""FanOutWindow draws elements lazily and keeps the fan-out's contract (PIR-904)."""

from __future__ import annotations

import asyncio
import unittest
from collections.abc import Iterator, Mapping
from typing import Any

from pirn.core.fan_out_window import FanOutWindow


class _DrawCounter:
    """An element source that counts how many elements were drawn from it."""

    def __init__(self, count: int) -> None:
        self.drawn = 0
        self._count = count

    def calls(self) -> Iterator[Mapping[str, Any]]:
        for index in range(self._count):
            self.drawn += 1
            yield {"index": index}


class _Elements:
    """Element runners that record what ran and how far ahead the source was drawn."""

    def __init__(self, source: _DrawCounter) -> None:
        self.source = source
        self.live = 0
        self.peak_live = 0
        self.max_drawn_ahead = 0
        self.settled = 0
        self.cancelled: list[int] = []

    async def sleepy(self, call: Mapping[str, Any], window: FanOutWindow) -> int:
        self.live += 1
        self.peak_live = max(self.peak_live, self.live)
        self.max_drawn_ahead = max(self.max_drawn_ahead, self.source.drawn - self.settled)
        try:
            # Later elements finish first, so completion order is not element order.
            await asyncio.sleep(0.001 * (5 - call["index"] % 5))
            return call["index"] * 10
        finally:
            self.live -= 1
            self.settled += 1
            window.release_slot()

    async def fails_at_two(self, call: Mapping[str, Any], window: FanOutWindow) -> int:
        try:
            if call["index"] == 2:
                raise ValueError("element 2")
            await asyncio.sleep(1)
            return call["index"]
        except asyncio.CancelledError:
            self.cancelled.append(call["index"])
            raise
        finally:
            window.release_slot()


class TestFanOutWindow(unittest.IsolatedAsyncioTestCase):
    async def test_outputs_are_in_element_order(self) -> None:
        # Arrange
        source = _DrawCounter(23)
        elements = _Elements(source)
        window = FanOutWindow(source.calls(), 23, 4, elements.sleepy)

        # Act
        outputs = await window.run()

        # Assert
        self.assertEqual(outputs, [index * 10 for index in range(23)])

    async def test_only_limit_elements_are_drawn_ahead_of_those_settled(self) -> None:
        # Arrange
        source = _DrawCounter(100)
        elements = _Elements(source)
        window = FanOutWindow(source.calls(), 100, 3, elements.sleepy)

        # Act
        await window.run()

        # Assert
        self.assertEqual(elements.peak_live, 3)
        self.assertLessEqual(elements.max_drawn_ahead, 3)
        self.assertEqual(source.drawn, 100)

    async def test_no_limit_starts_every_element_at_once(self) -> None:
        # Arrange
        source = _DrawCounter(12)
        elements = _Elements(source)
        window = FanOutWindow(source.calls(), 12, None, elements.sleepy)

        # Act
        await window.run()

        # Assert
        self.assertEqual(elements.peak_live, 12)

    async def test_the_first_failure_cancels_the_rest_and_draws_no_further(self) -> None:
        # Arrange
        source = _DrawCounter(50)
        elements = _Elements(source)
        window = FanOutWindow(source.calls(), 50, 4, elements.fails_at_two)

        # Act / Assert
        with self.assertRaisesRegex(ValueError, "element 2"):
            await window.run()
        # The failed element's freed slot started element 4, as the semaphore
        # woke the next waiter; it is cancelled with the rest, and nothing past
        # it was ever drawn.
        self.assertEqual(sorted(elements.cancelled), [0, 1, 3, 4])
        self.assertEqual(source.drawn, 5)

    async def test_an_empty_fan_out_returns_no_outputs(self) -> None:
        # Arrange
        source = _DrawCounter(0)
        elements = _Elements(source)
        window = FanOutWindow(source.calls(), 0, 2, elements.sleepy)

        # Act
        outputs = await window.run()

        # Assert
        self.assertEqual(outputs, [])


if __name__ == "__main__":
    unittest.main()
