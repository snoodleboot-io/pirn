from __future__ import annotations

import asyncio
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

    This holds a strong reference to every scheduled task until it settles.
    A task that finishes cleanly, or is cancelled, is dropped.  A task that
    fails is logged at ERROR the moment it fails, because the store's owner
    may never call ``close()``.  It is kept until :meth:`drain` raises it.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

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
        task.add_done_callback(self._settled)

    def _settled(self, task: asyncio.Task[None]) -> None:
        """Drop a task that settled cleanly; log one that failed and keep it."""
        if task.cancelled() or task.exception() is None:
            self._tasks.pop(task, None)
            return
        PendingRegistrations._logger.error(
            "%s: background registration of knot %r failed; close() raises it",
            self._store_name,
            self._tasks.get(task),
            exc_info=task.exception(),
        )

    async def drain(self) -> None:
        """Wait for every pending registration, then raise if any failed.

        A cancelled registration is not a failure: whoever cancelled it
        already knows it did not finish.

        Raises:
            KnotRegistrationError: If one or more registrations raised.  Its
                ``__cause__`` is the first failure.
        """
        if not self._tasks:
            return
        pending = list(self._tasks.items())
        self._tasks.clear()
        results = await asyncio.gather(*(task for task, _ in pending), return_exceptions=True)
        knot_ids: list[str] = []
        failures: list[BaseException] = []
        for (_, knot_id), result in zip(pending, results, strict=True):
            if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError):
                knot_ids.append(knot_id)
                failures.append(result)
        if failures:
            raise KnotRegistrationError(knot_ids, failures) from failures[0]
