"""Dispatcher tests, including ThreadDispatcher."""

from __future__ import annotations

import asyncio
import functools
import threading
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_factory import KnotFactory
from pirn.core.parameter import Parameter
from pirn.core.run_context_vars import RunContextVars
from pirn.core.run_request import RunRequest
from pirn.engine.dispatchers.local_dispatcher import LocalDispatcher
from pirn.engine.dispatchers.thread_dispatcher import ThreadDispatcher
from pirn.tapestry import Tapestry


@KnotFactory.knot
def sync_double(x: int) -> int:
    """A sync knot; will run in the dispatcher's thread when used with
    ThreadDispatcher."""
    return x * 2


@KnotFactory.knot
async def async_double(x: int) -> int:
    return x * 2


def test_local_dispatcher_name():
    assert LocalDispatcher().name == "LocalDispatcher"


async def test_thread_dispatcher_name():
    d = ThreadDispatcher(max_workers=2)
    try:
        assert d.name == "ThreadDispatcher"
    finally:
        await d.shutdown()


async def test_local_dispatcher_runs_pipeline():
    with Tapestry(dispatcher=LocalDispatcher()) as t:
        p = Parameter("x", int, default=5)
        async_double(x=p, _config=KnotConfig(id="d"))

    result = await t.run(RunRequest())
    assert result.dispatcher == "LocalDispatcher"
    assert result.outputs["d"] == 10


async def test_thread_dispatcher_runs_pipeline():
    dispatcher = ThreadDispatcher(max_workers=4)
    try:
        with Tapestry(dispatcher=dispatcher) as t:
            p = Parameter("x", int, default=5)
            sync_double(x=p, _config=KnotConfig(id="d"))

        result = await t.run(RunRequest())
        assert result.dispatcher == "ThreadDispatcher"
        assert result.outputs["d"] == 10
    finally:
        await dispatcher.shutdown()


async def test_thread_dispatcher_actually_uses_a_thread():
    """Verify a sync knot actually runs in a different thread than main."""
    main_thread = threading.get_ident()
    captured: dict[str, int] = {}

    @KnotFactory.knot
    def capture(x: int) -> int:
        captured["tid"] = threading.get_ident()
        return x

    dispatcher = ThreadDispatcher(max_workers=2)
    try:
        with Tapestry(dispatcher=dispatcher) as t:
            p = Parameter("x", int, default=1)
            capture(x=p, _config=KnotConfig(id="c"))
        await t.run(RunRequest())
    finally:
        await dispatcher.shutdown()

    assert "tid" in captured
    assert captured["tid"] != main_thread


@KnotFactory.knot
async def probe_run_context() -> str:
    """Report whether the engine's ambient contextvars survived the hop."""

    history_seen = RunContextVars.history.get(None) is not None
    run_id_seen = bool(RunContextVars.run_id.get(None))
    return f"history={history_seen} run_id={run_id_seen}"


async def test_thread_dispatcher_propagates_run_contextvars():
    """A knot on a worker thread must still see the run it belongs to.

    `run_in_executor` does not carry the ambient context. Before PIR-767 a knot
    dispatched to a thread saw `RunContextVars.history` and `RunContextVars.run_id` unset,
    so any inner run it started was written to no store and orphaned from its
    parent. Fixed by running the callable inside `contextvars.copy_context()`.
    """
    dispatcher = ThreadDispatcher(max_workers=2)
    try:
        with Tapestry(dispatcher=dispatcher) as t:
            probe_run_context(_config=KnotConfig(id="probe"))
        result = await t.run(RunRequest())
        assert result.succeeded
        assert result.outputs["probe"] == "history=True run_id=True"
    finally:
        await dispatcher.shutdown()


async def test_thread_dispatcher_keeps_its_own_executor():
    """The fix must not quietly swap the dedicated pool for the default one.

    `asyncio.to_thread` would copy the context too, but always uses the default
    executor — which would make `max_workers` and `shutdown()` no-ops.
    """
    dispatcher = ThreadDispatcher(max_workers=3)
    try:
        assert dispatcher._executor._max_workers == 3
    finally:
        await dispatcher.shutdown()


def test_local_dispatcher_runs_containers_on_itself():
    """The default ``dispatcher_for_container`` is the identity (PIR-870)."""
    dispatcher = LocalDispatcher()
    assert dispatcher.dispatcher_for_container(object()) is dispatcher  # pyright: ignore[reportArgumentType]  # plain object on purpose: container is opaque to the dispatcher


async def test_thread_dispatcher_routes_containers_to_a_local_dispatcher():
    """A container must not spend a pool worker awaiting its own inner run (PIR-870)."""
    dispatcher = ThreadDispatcher(max_workers=2)
    try:
        container_dispatcher = dispatcher.dispatcher_for_container(object())  # pyright: ignore[reportArgumentType]  # plain object on purpose: container is opaque to the dispatcher
        assert isinstance(container_dispatcher, LocalDispatcher)
        # Stable across calls: it is one shared instance, not built fresh
        # each time.
        assert dispatcher.dispatcher_for_container(object()) is container_dispatcher  # pyright: ignore[reportArgumentType]  # plain object on purpose: container is opaque to the dispatcher
    finally:
        await dispatcher.shutdown()


class _Occupancy:
    """Counts knots inside their critical section and holds them there.

    Each knot stays in until :meth:`open` is called, so the number inside is
    exactly the number the dispatcher is running at once.  Guarded by a
    thread condition because the knots run on pool threads.
    """

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self.in_flight = 0
        self.peak = 0
        self._released = False

    def occupy(self) -> None:
        with self._cond:
            self.in_flight += 1
            self.peak = max(self.peak, self.in_flight)
            self._cond.notify_all()
            # Bounded: a regression must fail the test, not hang the worker.
            released = self._cond.wait_for(self._is_released, timeout=20)
            self.in_flight -= 1
        if not released:
            raise TimeoutError("the test never released the occupying knots")

    def wait_for_at_least(self, count: int, timeout: float) -> bool:
        with self._cond:
            return self._cond.wait_for(functools.partial(self._has_at_least, count), timeout)

    def open(self) -> None:
        with self._cond:
            self._released = True
            self._cond.notify_all()

    def _is_released(self) -> bool:
        return self._released

    def _has_at_least(self, count: int) -> bool:
        return self.in_flight >= count


class _Occupier(Knot):
    """Occupies one dispatcher slot until the test releases it."""

    def __init__(self, *, probe: _Occupancy, **kwargs: Any) -> None:
        self._probe = probe
        super().__init__(**kwargs)

    async def process(self, **_inputs: Any) -> str:
        # Blocks this knot's pool thread, as a sync knot does.
        self._probe.occupy()
        return self.knot_id


async def test_a_run_never_exceeds_the_declared_thread_capacity():
    """No ``ConcurrencyLimits``: the dispatcher's declared capacity is the only cap (PIR-850)."""
    # Arrange: three times as many independent knots as pool threads, and an
    # unbounded gate, so the engine hands all of them over at once.
    dispatcher = ThreadDispatcher(max_workers=3)
    capacity = dispatcher.capacity
    assert capacity == 3
    probe = _Occupancy()
    with Tapestry(dispatcher=dispatcher) as t:
        p = Parameter("x", int, default=1)
        for i in range(capacity * 3):
            _Occupier(x=p, probe=probe, _config=KnotConfig(id=f"k{i}"))

    run = asyncio.ensure_future(t.run(RunRequest()))
    try:
        # Act: wait for the pool to fill, then give an over-sized pool every
        # chance to start one more.  A correct pool makes the second wait
        # time out; load can only make it pass more easily, never fail.
        filled = await asyncio.to_thread(probe.wait_for_at_least, capacity, 20.0)
        overflowed = await asyncio.to_thread(probe.wait_for_at_least, capacity + 1, 0.5)
        probe.open()
        result = await asyncio.wait_for(run, timeout=30.0)
    finally:
        probe.open()
        if not run.done():
            run.cancel()
        await dispatcher.shutdown(wait=False)

    # Assert
    assert filled
    assert not overflowed
    assert result.succeeded
    assert probe.peak == capacity
    assert all(result.outputs[f"k{i}"] == f"k{i}" for i in range(capacity * 3))
