"""``Knot.__call__`` and cancellation (PIR-849).

A knot that raises ``asyncio.CancelledError`` itself is reporting an outcome
and becomes ``Err`` like any other exception.  A cancellation of the *task*
running the knot is not the knot's to report: it propagates, so
``asyncio.wait_for`` can raise ``TimeoutError`` and a cancelled run raises
instead of returning a failed ``RunResult``.

A test that cancels a running knot first waits for the knot to report that it
started (``_Started``) rather than sleeping for a guessed interval: a
cancellation that lands before the knot runs propagates whatever the knot
would have done, so the test would pass without exercising it.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from pirn.core.err import Err
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.map import Map
from pirn.core.ok import Ok
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry
from pirn.tapestry import Tapestry


class _SelfCancelling(Knot):
    async def process(self, x: int, **_: Any) -> int:
        raise asyncio.CancelledError


class _Started:
    """Counts the knots that reached ``process`` and wakes a test waiting on them."""

    def __init__(self) -> None:
        self.count = 0
        self._changed = asyncio.Event()

    def record(self) -> None:
        self.count += 1
        self._changed.set()

    async def wait(self, count: int = 1, timeout: float = 20.0) -> None:
        """Return once ``count`` knots have started; fail after ``timeout`` seconds."""
        async with asyncio.timeout(timeout):
            while self.count < count:
                self._changed.clear()
                await self._changed.wait()


class _Slow(Knot):
    def __init__(self, *, started: _Started, **kwargs: Any) -> None:
        self._started = started
        super().__init__(**kwargs)

    async def process(self, x: int, **_: Any) -> int:
        self._started.record()
        await asyncio.sleep(10)
        return x


class _SlowSub(SubTapestry):
    def __init__(self, *, started: _Started, **kwargs: Any) -> None:
        self._started = started
        super().__init__(**kwargs)

    async def process(self, x: int, **_: Any) -> Knot:
        p = Parameter("x", int, default=x, _config=KnotConfig(id="p"))
        return _Slow(x=p, started=self._started, _config=KnotConfig(id="slow"))


def _upstream() -> Parameter:
    return Parameter("x", int, default=1, _config=KnotConfig(id="up"))


async def test_a_self_raised_cancelled_error_becomes_err() -> None:
    # Arrange
    knot = _SelfCancelling(x=_upstream(), _config=KnotConfig(id="k"))

    # Act
    result = await knot({"x": 1})

    # Assert
    assert isinstance(result, Err)
    assert result.record.exc_type == "CancelledError"


async def test_a_task_cancellation_propagates_out_of_call() -> None:
    # Arrange
    started = _Started()
    knot = _Slow(x=_upstream(), started=started, _config=KnotConfig(id="k"))
    task = asyncio.create_task(knot({"x": 1}))
    await started.wait()

    # Act
    task.cancel()

    # Assert
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_timeout_around_call_raises_timeout_error() -> None:
    # Arrange: this is the property KnotConfig.timeout depends on -- a
    # swallowed cancellation would make wait_for return the Err instead.
    knot = _Slow(x=_upstream(), started=_Started(), _config=KnotConfig(id="k"))

    # Act / Assert
    with pytest.raises(TimeoutError):
        await asyncio.wait_for(knot({"x": 1}), timeout=0.01)


async def test_a_task_cancellation_propagates_out_of_a_fan_out() -> None:
    # Arrange
    started = _Started()
    knot = _Slow(x=Map(_upstream()), started=started, _config=KnotConfig(id="k"))
    task = asyncio.create_task(knot({"x": [1, 2, 3]}))
    await started.wait(3)

    # Act
    task.cancel()

    # Assert
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_task_cancellation_propagates_out_of_a_sub_tapestry() -> None:
    # Arrange
    started = _Started()
    with Tapestry():
        sub = _SlowSub(x=_upstream(), started=started, _config=KnotConfig(id="sub"))
    task = asyncio.create_task(sub({"x": 1}))
    await started.wait()

    # Act
    task.cancel()

    # Assert
    with pytest.raises(asyncio.CancelledError):
        await task


async def test_a_cancelled_fan_out_winds_its_elements_down() -> None:
    # Arrange: ``asyncio.wait`` leaves what it waited on running when the
    # waiter is cancelled, so the elements have to be cancelled explicitly --
    # and awaited, so their cleanup has run by the time the caller sees the
    # cancellation.
    started = _Started()
    cancelled: list[int] = []
    finished: list[int] = []

    class _Element(Knot):
        async def process(self, x: int, **_: Any) -> int:
            started.record()
            try:
                await asyncio.sleep(10)
            except asyncio.CancelledError:
                cancelled.append(x)
                raise
            finished.append(x)
            return x

    knot = _Element(x=Map(_upstream()), _config=KnotConfig(id="k"))
    task = asyncio.create_task(knot({"x": [1, 2, 3]}))
    await started.wait(3)

    # Act
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    # Assert
    assert sorted(cancelled) == [1, 2, 3]
    assert finished == []


async def test_an_element_that_cancels_itself_is_an_err_and_stops_its_siblings() -> None:
    # Arrange: a cancelled element task makes ``Future.exception()`` re-raise,
    # which would escape the scan and leave the siblings running.
    finished: list[int] = []

    class _FirstSelfCancels(Knot):
        async def process(self, x: int, **_: Any) -> int:
            if x == 1:
                raise asyncio.CancelledError
            await asyncio.sleep(0.2)
            finished.append(x)
            return x

    knot = _FirstSelfCancels(x=Map(_upstream()), _config=KnotConfig(id="k"))

    # Act
    result = await knot({"x": [1, 2, 3]})

    # Assert
    assert isinstance(result, Err)
    assert result.record.exc_type == "CancelledError"
    await asyncio.sleep(0.3)
    assert finished == []


async def test_an_ordinary_exception_is_still_an_err() -> None:
    # Arrange
    class _Boom(Knot):
        async def process(self, x: int, **_: Any) -> int:
            raise RuntimeError("boom")

    knot = _Boom(x=_upstream(), _config=KnotConfig(id="k"))

    # Act
    result = await knot({"x": 1})

    # Assert
    assert isinstance(result, Err)
    assert result.record.exc_type == "RuntimeError"


async def test_a_successful_call_is_unaffected() -> None:
    # Arrange
    class _Double(Knot):
        async def process(self, x: int, **_: Any) -> int:
            return x * 2

    knot = _Double(x=_upstream(), _config=KnotConfig(id="k"))

    # Act
    result = await knot({"x": 2})

    # Assert
    assert result == Ok(value=4)


def test_is_task_cancellation_ignores_other_exceptions() -> None:
    assert not Knot._is_task_cancellation(RuntimeError("x"))


def test_is_task_cancellation_is_false_outside_a_task() -> None:
    assert not Knot._is_task_cancellation(asyncio.CancelledError())
