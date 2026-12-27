"""FanOutWindow — runs a fan-out's elements, starting each only when a slot is free."""

from __future__ import annotations

import asyncio
import contextvars
from collections import deque
from collections.abc import Callable, Coroutine, Iterator, Mapping
from functools import partial
from typing import Any


class FanOutWindow:
    """Run one ``process()`` call per fan-out element, at most ``limit`` at a time.

    ``Knot._fan_out`` used to build every element's kwargs and create every
    element's task up front, and let a semaphore hold all but ``limit`` of them
    back: a ``Map`` over a million items under ``max_in_flight=4`` held a
    million call dicts and a million parked tasks (~1.9 KB per item, PIR-904).
    The window instead draws the next element's kwargs from *calls* and creates
    its task only when a slot is free for it, so a bounded fan-out holds
    O(``limit``) elements in flight plus one result slot per element.

    Behaviour is the semaphore's, made explicit:

    * **Slots.**  An element holds a slot while one attempt of its
      ``process()`` runs.  ``limit=None`` means no cap: every element starts
      at once.
    * **Un-started elements first.**  A freed slot starts the next element, in
      element order; only when every element has started does it pass to an
      element waiting to retry, in the order they asked.  With the semaphore
      every element's task queued for a slot before any could fail, so this is
      the order it granted slots in.
    * **Retries.**  An element releases its slot between attempts and asks for
      one again (:meth:`hold_retry_slot`) before the next.
    * **First failure cancels the rest.**  The window wakes when an element
      fails (or is cancelled) or when every element is done.  The failure
      raised is the earliest one *in element order* among the elements
      settled by then; every element still running is cancelled and drained,
      and no further element is started.
    * **Cancellation.**  If the knot's own task is cancelled while elements
      run, they are cancelled and drained before the cancellation propagates
      (PIR-849).

    Each element task runs in its own copy of the context the window was
    started in, exactly as a task created up front by the knot would.
    """

    def __init__(
        self,
        calls: Iterator[Mapping[str, Any]],
        count: int,
        limit: int | None,
        run_element: Callable[[Mapping[str, Any], FanOutWindow], Coroutine[Any, Any, Any]],
    ) -> None:
        """Prepare to run *count* elements whose kwargs *calls* yields in order.

        Args:
            calls: The ``process()`` kwargs of each element, in element order.
                Drawn lazily, one element at a time as it starts.
            count: How many elements *calls* yields.
            limit: The most elements that may hold a slot at once, or ``None``.
            run_element: Runs one element to completion (all its attempts),
                given its kwargs and this window for its retry slots.
        """
        self._calls = calls
        self._count = count
        self._limit = limit
        self._run_element = run_element
        self._results: list[Any] = [None] * count
        # Elements started and not yet settled, by element index.
        self._running: dict[int, asyncio.Future[Any]] = {}
        # Settled elements that failed: index -> exception (``None`` = cancelled).
        self._failures: dict[int, BaseException | None] = {}
        self._started = 0
        self._remaining = count
        self._launching = True
        self._free = 0
        self._retry_waiters: deque[asyncio.Future[None]] = deque()
        self._settled: asyncio.Future[None] | None = None
        self._context: contextvars.Context | None = None

    async def run(self) -> list[Any]:
        """Run every element and return their outputs in element order.

        Raises:
            BaseException: The earliest element failure, in element order,
                after cancelling and draining the elements still running; a
                cancelled element is reported as a fresh
                ``asyncio.CancelledError``.  Or the cancellation of the
                caller's own task, once every element has wound down.
        """
        if self._count == 0:
            return []
        loop = asyncio.get_running_loop()
        self._settled = loop.create_future()
        self._context = contextvars.copy_context()
        if self._limit is None:
            while self._start_next():
                pass
        else:
            self._free = self._limit
            while self._free > 0 and self._start_next():
                self._free -= 1
        try:
            await self._settled
        except BaseException:
            # The caller's task was cancelled while the elements ran.
            await self._drain()
            raise
        failure = self._first_failure()
        if failure is None:
            return self._results
        await self._drain()
        raise failure

    async def hold_retry_slot(self) -> None:
        """Wait for a slot for a retry attempt of an element.

        The first attempt runs in the slot the element was started with; every
        later one asks here, behind any element not yet started.
        """
        if self._limit is None:
            return
        if self._free > 0:
            self._free -= 1
            return
        waiter: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._retry_waiters.append(waiter)
        try:
            await waiter
        except BaseException:
            if waiter.done() and not waiter.cancelled():
                # Granted the slot, then cancelled before using it: pass it on.
                self.release_slot()
            else:
                self._retry_waiters.remove(waiter)
            raise

    def release_slot(self) -> None:
        """Give back the slot one attempt held: to the next element, else a retry."""
        if self._limit is None:
            return
        if self._start_next():
            return
        while self._retry_waiters:
            waiter = self._retry_waiters.popleft()
            if not waiter.done():
                waiter.set_result(None)
                return
        self._free += 1

    # ------------------------------------------------------------ internals

    def _start_next(self) -> bool:
        """Start the next element, if any is left and starting is still allowed."""
        if not self._launching or self._started == self._count:
            return False
        call = next(self._calls)
        index = self._started
        self._started += 1
        assert self._context is not None, "run() sets the context before starting elements"
        task = asyncio.get_running_loop().create_task(
            self._run_element(call, self), context=self._context.copy()
        )
        self._running[index] = task
        task.add_done_callback(partial(self._element_settled, index))
        return True

    def _element_settled(self, index: int, task: asyncio.Future[Any]) -> None:
        self._running.pop(index, None)
        self._remaining -= 1
        if task.cancelled():
            self._failures[index] = None
        else:
            exc = task.exception()
            if exc is None:
                self._results[index] = task.result()
            else:
                self._failures[index] = exc
        settled = self._settled
        if settled is None or settled.done():
            return
        if self._remaining == 0 or index in self._failures:
            settled.set_result(None)

    def _first_failure(self) -> BaseException | None:
        """The failure of the earliest settled element, in element order, if any.

        An element can have finished without its done-callback having run yet,
        so the elements still listed as running are read too.  A cancelled
        element is reported as a fresh ``CancelledError``: reading its
        exception would re-raise the cancellation mid-scan (PIR-849).
        """
        candidates: dict[int, BaseException | None] = dict(self._failures)
        for index, task in self._running.items():
            if not task.done():
                continue
            if task.cancelled():
                candidates[index] = None
                continue
            exc = task.exception()
            if exc is not None:
                candidates[index] = exc
        if not candidates:
            return None
        first = candidates[min(candidates)]
        return asyncio.CancelledError() if first is None else first

    async def _drain(self) -> None:
        """Start nothing more; cancel every running element and wait for all of them."""
        self._launching = False
        outstanding = [task for task in self._running.values() if not task.done()]
        for task in outstanding:
            task.cancel()
        if outstanding:
            await asyncio.wait(outstanding)
