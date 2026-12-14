from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pirn.core.knot import Knot
    from pirn.core.result import Result


class Dispatcher:
    """Interface: runs a knot somewhere and returns its Result.

    Every dispatcher -- in-process (``LocalDispatcher``, ``ThreadDispatcher``)
    or process-boundary (``RayDispatcher``, ``DaskDispatcher``,
    ``CeleryDispatcher``) -- inherits this class, so code written against
    ``Dispatcher`` may rely on the whole contract:

    * ``name`` -- the label recorded on every ``KnotLineage`` row.
    * ``async dispatch(knot, inputs) -> Result`` -- run one attempt of one
      knot.  Never raises for a knot failure: ``Knot.__call__`` wraps it in
      ``Err``.
    * ``capacity`` -- how many knots this dispatcher itself can run at once,
      or ``None`` when it has no cap of its own or the cap is decided
      remotely.
    * ``dispatcher_for_container(knot)`` -- where a container knot runs.
    * ``async shutdown()`` -- release what the dispatcher owns.

    Implementations inherit and override ``name``, ``dispatch`` and
    ``capacity``; ``dispatcher_for_container`` and ``shutdown`` have
    defaults.

    Capacity and concurrency limits are separate ceilings.  A run's
    ``ConcurrencyLimits`` (``max_in_flight``, group caps) are enforced by the
    engine's admission gate *before* a knot reaches the dispatcher; the
    dispatcher's ``capacity`` then bounds how many admitted knots actually
    execute at once.  The effective ceiling is the smaller of the two.  The
    gate lives in the driver process: it meters every knot the engine hands
    to a dispatcher, but it does not travel with a knot to a remote worker,
    so an inner run that starts *on* a Ray, Dask or Celery worker is not
    metered by it (see those dispatchers' docstrings).
    """

    @property
    def name(self) -> str:
        raise NotImplementedError(f"{type(self).__name__} must implement name")

    @property
    def capacity(self) -> int | None:
        """How many knots this dispatcher can execute at once.

        An ``int`` is a cap the dispatcher itself enforces and knows: a knot
        dispatched while that many are already running waits for one to
        finish.  ``None`` means the dispatcher declares no such number --
        either it has no slots of its own (``LocalDispatcher``) or the
        number is owned by something outside this process (a Ray, Dask or
        Celery cluster, which can resize while a run is in progress).
        ``None`` never means "zero".

        Returns:
            The dispatcher's own concurrency cap, or ``None``.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement capacity")

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        raise NotImplementedError(f"{type(self).__name__} must implement dispatch()")

    def dispatcher_for_container(self, knot: Knot) -> Dispatcher:
        """Return the dispatcher a *container* knot should run on instead of this one.

        A container knot (``SubTapestry``, ``LoopSubTapestry``, a loop
        iteration -- ``type(knot)._holds_admission_slot`` is ``False``)
        spends nearly all of its time awaiting its own inner run rather than
        doing work itself; it is I/O-shaped, not CPU- or blocking-I/O-shaped.
        The default answer is this dispatcher itself: most dispatchers run a
        container exactly like any other knot. A dispatcher whose ordinary
        path would waste a scarce resource on that wait -- a
        ``ThreadDispatcher`` pool worker sitting idle while the container's
        inner leaves queue up for the very same pool -- overrides this to
        hand back something cheaper (PIR-870).

        Args:
            knot: The container knot about to be dispatched.

        Returns:
            The dispatcher to run *knot* on.  Defaults to ``self``.
        """
        return self

    async def shutdown(self) -> None:
        """Release what this dispatcher owns: a pool, a client, a runtime.

        Idempotent: a second call is a no-op.  The default owns nothing and
        does nothing.  A ``Tapestry`` never shuts down the dispatcher it was
        given -- whoever built the dispatcher owns its lifetime.
        """
