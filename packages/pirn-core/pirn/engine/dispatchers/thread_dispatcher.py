from __future__ import annotations

import asyncio
import contextvars
import os
import sys
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any

from pirn.engine.dispatchers.dispatcher import Dispatcher
from pirn.engine.dispatchers.local_dispatcher import LocalDispatcher

if TYPE_CHECKING:
    from pirn.core.knot import Knot
    from pirn.core.result import Result


class ThreadDispatcher(Dispatcher):
    """Run knots in this dispatcher's own thread pool.

    For CPU-bound or blocking-IO knots that should not stall the event
    loop.  asyncio.run spins a fresh event loop per knot inside the
    worker thread — cost is per-knot and small.

    **Capacity is declared.**  The pool has ``max_workers`` threads and each
    dispatched knot holds one for its whole run, so at most ``max_workers``
    knots execute at once whatever the run's ``ConcurrencyLimits`` allow;
    the rest wait in the pool's queue.  ``ThreadDispatcher()`` resolves the
    default at construction -- :meth:`default_max_workers`, the same size
    ``ThreadPoolExecutor`` picks on its own, ``min(32, cpus + 4)`` -- and
    reports it through ``max_workers`` and ``capacity`` (PIR-850).  Pass
    ``max_workers`` to choose a different number.

    The dispatched knot runs under a **copy of the caller's context**, so the
    contextvars the engine relies on — ``RunContextVars.history``, ``RunContextVars.run_id``
    — survive the thread hop.  Without that, a knot that starts an inner run on
    a worker thread cannot see the store the outer run is writing to: the inner
    run is recorded nowhere and is orphaned from its parent.  See PIR-767.

    This is available only because the hop is in-process.  A dispatcher that
    crosses a **process** boundary (Ray, Dask, Celery) cannot propagate
    contextvars — the target interpreter has its own, and the values here are
    live objects rather than anything serialisable.  Knots that depend on
    ambient run context must not be scheduled onto those backends.

    A container knot (``SubTapestry``, ``LoopSubTapestry``, a loop iteration)
    dispatched here would otherwise occupy one pool worker for as long as it
    takes its *inner* run to finish -- including that inner run's own leaves,
    which need a worker of this very pool to make progress.  A pool sized to
    the outer run's own leaf concurrency then deadlocks or serializes far
    more than intended.  ``dispatcher_for_container`` answers with a shared
    ``LocalDispatcher`` instead, so the container runs on the event loop --
    it is I/O-shaped, mostly just awaiting -- and only its leaves spend pool
    workers (PIR-870).
    """

    @staticmethod
    def __run_in_thread(knot: Knot, inputs: dict[str, Any]) -> Result[Any]:
        return asyncio.run(knot(inputs))

    def __init__(self, max_workers: int | None = None) -> None:
        """Build the pool.

        Args:
            max_workers: Pool size, which is this dispatcher's capacity.
                ``None`` (the default) means :meth:`default_max_workers`,
                resolved here so the number is fixed and readable.

        Raises:
            TypeError: ``max_workers`` is not an ``int`` (or is a ``bool``).
            ValueError: ``max_workers`` is less than one.
        """
        if max_workers is not None and (
            not isinstance(max_workers, int) or isinstance(max_workers, bool)
        ):
            raise TypeError(
                f"ThreadDispatcher: max_workers must be an int or None, "
                f"got {type(max_workers).__name__}"
            )
        if max_workers is not None and max_workers < 1:
            raise ValueError(f"ThreadDispatcher: max_workers must be at least 1, got {max_workers}")
        self._max_workers = (
            max_workers if max_workers is not None else ThreadDispatcher.default_max_workers()
        )
        self._executor = ThreadPoolExecutor(
            max_workers=self._max_workers,
            thread_name_prefix="pirn-thread",
        )
        self._container_dispatcher = LocalDispatcher()

    @staticmethod
    def default_max_workers() -> int:
        """The pool size ``ThreadDispatcher()`` uses: ``ThreadPoolExecutor``'s own default.

        ``min(32, cpus + 4)``, where *cpus* is the CPUs this process may use
        (``os.process_cpu_count()`` from Python 3.13, ``os.cpu_count()``
        before) -- the formula ``concurrent.futures`` applies when it is
        given ``max_workers=None``.  It is computed here rather than left to
        the executor so the number is declared and readable.
        """
        if sys.version_info >= (3, 13):
            cpus = os.process_cpu_count()
        else:
            cpus = os.cpu_count()
        return min(32, (cpus or 1) + 4)

    @property
    def name(self) -> str:
        return "ThreadDispatcher"

    @property
    def max_workers(self) -> int:
        """The pool size: how many knots run at once on this dispatcher."""
        return self._max_workers

    @property
    def capacity(self) -> int | None:
        """``max_workers`` -- a knot holds one pool thread while it runs.

        A container knot holds none: it runs on the event loop
        (``dispatcher_for_container``), so only leaves count against it.
        """
        return self._max_workers

    def dispatcher_for_container(self, knot: Knot) -> Dispatcher:
        """Run a container knot on the event loop instead of a pool worker."""
        return self._container_dispatcher

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        loop = asyncio.get_running_loop()
        # `run_in_executor` does not carry the ambient context across the hop,
        # so run the callable inside a copy of it. `asyncio.to_thread` would
        # copy the context for us but always uses the *default* executor, which
        # would silently discard this dispatcher's own pool — and with it
        # `max_workers` and `shutdown()`.
        context = contextvars.copy_context()
        payload = dict(inputs)
        return await loop.run_in_executor(
            self._executor, self._run_with_context, context, knot, payload
        )

    @staticmethod
    def _run_with_context(
        context: contextvars.Context, knot: Knot, payload: dict[str, Any]
    ) -> Result[Any]:
        return context.run(ThreadDispatcher.__run_in_thread, knot, payload)

    async def shutdown(self, wait: bool = True) -> None:
        """Shut down the underlying pool.  Safe to call multiple times.

        Args:
            wait: Block until running knots finish.  The join happens on a
                helper thread, so the event loop keeps running meanwhile.
        """
        await asyncio.to_thread(self._executor.shutdown, wait)
