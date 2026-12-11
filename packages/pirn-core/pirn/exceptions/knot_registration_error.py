"""Raised when a store's background knot registration did not persist."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class KnotRegistrationError(PirnError):
    """One or more background ``aregister`` writes failed.

    A store's synchronous ``register()`` called from inside a running event
    loop cannot await its backend write, so it schedules it as a task.  The
    store keeps that task and raises this from ``close()`` when it failed,
    rather than letting the failure disappear with the task.  ``__cause__``
    is the first failure.

    Attributes:
        knot_ids: The knots whose registration failed, in scheduling order.
        failures: The exception each of those registrations raised, in the
            same order.
    """

    def __init__(self, knot_ids: list[str], failures: list[BaseException]) -> None:
        super().__init__(f"background registration failed for knot(s) {knot_ids!r}")
        self.knot_ids = knot_ids
        self.failures = failures
