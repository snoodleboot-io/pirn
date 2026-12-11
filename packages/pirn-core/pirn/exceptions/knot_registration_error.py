"""Raised when a store's background knot registration did not persist."""

from __future__ import annotations

from pirn.exceptions.pirn_error import PirnError


class KnotRegistrationError(PirnError):
    """One or more background ``aregister`` writes did not persist.

    A store's synchronous ``register()`` called from inside a running event
    loop cannot await its backend write, so it schedules it as a task.  The
    store keeps that task and raises this from ``close()`` when the write
    failed or never finished, rather than letting it disappear with the task.
    ``__cause__`` is the first failure, when one raised.

    Attributes:
        knot_ids: The knots whose registration raised, in scheduling order.
        failures: The exception each of those registrations raised, in the
            same order.
        unfinished_knot_ids: The knots whose registration was still running
            when the drain timed out (and was cancelled), or was running on
            another event loop and could not be awaited.
    """

    def __init__(
        self,
        knot_ids: list[str],
        failures: list[BaseException],
        *,
        unfinished_knot_ids: list[str] | None = None,
    ) -> None:
        unfinished = unfinished_knot_ids or []
        parts: list[str] = []
        if knot_ids:
            parts.append(f"failed for knot(s) {knot_ids!r}")
        if unfinished:
            parts.append(f"did not finish for knot(s) {unfinished!r}")
        super().__init__(f"background registration {'; '.join(parts) or 'failed'}")
        self.knot_ids = knot_ids
        self.failures = failures
        self.unfinished_knot_ids = unfinished
