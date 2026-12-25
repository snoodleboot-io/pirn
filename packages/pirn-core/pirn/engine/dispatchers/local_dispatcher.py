from __future__ import annotations

from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pirn.engine.dispatchers.dispatcher import Dispatcher

if TYPE_CHECKING:
    from pirn.core.knot import Knot
    from pirn.core.result import Result


class LocalDispatcher(Dispatcher):
    """Run knots in the current event loop.

    Trivially awaits knot(inputs).  Knot.__call__ catches all exceptions
    and wraps results, so this dispatcher does nothing else.

    Capacity is ``None``: the dispatcher has no slots of its own, and async
    knots interleave on the loop without limit.  A sync
    ``@KnotFactory.knot`` is the exception worth knowing: its body is
    offloaded with ``asyncio.to_thread`` onto the running loop's *default
    executor*, so at most that executor's ``max_workers`` sync knots run at
    once (``min(32, cpus + 4)`` unless the application installed its own
    with ``loop.set_default_executor``).  That ceiling belongs to the event
    loop, not to this dispatcher; declare the number you want with
    ``ThreadDispatcher(max_workers=...)`` or ``ConcurrencyLimits`` instead
    of relying on it.
    """

    @property
    def name(self) -> str:
        return "LocalDispatcher"

    @property
    def capacity(self) -> int | None:
        """``None``: no cap of its own (see the class docstring for sync knots)."""
        return None

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        return await knot(inputs)
