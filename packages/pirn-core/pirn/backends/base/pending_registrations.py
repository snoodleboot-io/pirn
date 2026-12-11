from __future__ import annotations

import asyncio
import functools
import logging
from collections.abc import Coroutine
from typing import Any, ClassVar

from pirn.exceptions.knot_registration_error import KnotRegistrationError


class PendingRegistrations:
    """The background ``aregister`` writes a store's synchronous ``register()`` scheduled.

    ``register()`` called from inside a running event loop cannot await the
    backend write, so the write runs as a task.  Two things go wrong with a
    task nobody holds.  The event loop keeps only a weak reference to it, so
    it can be garbage-collected before it finishes.  And its exception has
    nowhere to go, so a failed write is lost.

    This holds a strong reference to every scheduled task until it settles:

    * a task that finishes cleanly is dropped;
    * a task that is cancelled is dropped and logged at WARNING, because the
      knot it was writing stays registered in-process but was never
      persisted.  The usual canceller is ``asyncio.run`` shutting the loop
      down, and nobody is told about that;
    * a task that fails is logged at ERROR the moment it fails, because the
      store's owner may never call ``close()``, and kept until :meth:`drain`
      raises it.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    #: How long :meth:`drain` waits for writes it cancelled on a timeout to
    #: unwind (release a pooled connection, say) before giving up on them.
    _cancel_grace_seconds: ClassVar[float] = 1.0

    def __init__(self, store_name: str) -> None:
        """Initialise an empty set of pending registrations.

        Args:
            store_name: The owning store's class name, used in log messages.
        """
        self._store_name = store_name
        self._tasks: dict[asyncio.Task[None], str] = {}

    @property
    def count(self) -> int:
        """Registrations still running, plus failed ones not yet drained."""
        return len(self._tasks)

    def schedule(self, knot_id: str, registration: Coroutine[Any, Any, None]) -> None:
        """Run ``registration`` as a task on the running loop and hold it.

        Args:
            knot_id: The knot the registration writes, named in any error.
            registration: The store's ``aregister(knot)`` coroutine.

        Raises:
            RuntimeError: If no event loop is running.
        """
        task = asyncio.get_running_loop().create_task(registration)
        self._tasks[task] = knot_id
        # The id is bound here rather than looked up when the task settles:
        # drain() may already have taken the task out of ``_tasks`` by then.
        task.add_done_callback(functools.partial(self._settled, knot_id))

    def _settled(self, knot_id: str, task: asyncio.Task[None]) -> None:
        """Drop a task that finished or was cancelled; log a failure and keep it."""
        if task.cancelled():
            self._tasks.pop(task, None)
            PendingRegistrations._logger.warning(
                "%s: background registration of knot %r was cancelled before it "
                "persisted; the knot is registered in this process only",
                self._store_name,
                knot_id,
            )
            return
        failure = task.exception()
        if failure is None:
            self._tasks.pop(task, None)
            return
        PendingRegistrations._logger.error(
            "%s: background registration of knot %r failed; close() raises it",
            self._store_name,
            knot_id,
            exc_info=failure,
        )

    async def drain(self, timeout: float | None = None) -> None:
        """Wait for every pending registration, then raise if any did not persist.

        Registrations scheduled while this waits are waited for too.  If this
        is itself cancelled, the writes are not: they keep running, stay
        held, and a later drain still reports them.

        A write cancelled by someone else is not reported here; it was
        already logged when it was cancelled.  A write running on another
        event loop cannot be awaited from this one: if it has not finished it
        is reported as unfinished rather than waited for.

        Args:
            timeout: Seconds to wait in total, or ``None`` to wait as long as
                the writes take.  Writes still running when it expires are
                cancelled and reported as unfinished.

        Raises:
            KnotRegistrationError: If one or more registrations raised, did
                not finish within ``timeout``, or belong to another loop.  Its
                ``__cause__`` is the first failure, if any raised.
        """
        loop = asyncio.get_running_loop()
        deadline = None if timeout is None else loop.time() + timeout
        knot_ids: list[str] = []
        failures: list[BaseException] = []
        unfinished: list[str] = []
        while self._tasks:
            snapshot = dict(self._tasks)
            ours = [task for task in snapshot if task.get_loop() is loop]
            remaining = None if deadline is None else max(0.0, deadline - loop.time())
            late: set[asyncio.Task[None]] = set()
            if ours:
                # asyncio.wait, unlike gather, does not cancel what it waits on
                # when this coroutine is cancelled, and ``_tasks`` is untouched
                # until every outcome below is recorded.
                _, still_running = await asyncio.wait(ours, timeout=remaining)
                late = set(still_running)
                for task in late:
                    task.cancel()
                if late:
                    await asyncio.wait(late, timeout=PendingRegistrations._cancel_grace_seconds)
            for task, knot_id in snapshot.items():
                self._tasks.pop(task, None)
                if task in late or not task.done():
                    unfinished.append(knot_id)
                    continue
                failure = None if task.cancelled() else task.exception()
                if failure is not None:
                    knot_ids.append(knot_id)
                    failures.append(failure)
            # Past the deadline the next pass waits zero seconds, so any write
            # registered meanwhile is cancelled and reported the same way.
        if failures or unfinished:
            error = KnotRegistrationError(knot_ids, failures, unfinished_knot_ids=unfinished)
            if failures:
                raise error from failures[0]
            raise error
