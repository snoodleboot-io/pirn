"""Dask-backed dispatcher.

Submits each knot to a Dask distributed ``Client``.  Each knot becomes
a Dask task; results come back as ``pirn.Result`` instances.

Construction:

* ``DaskDispatcher(client=<dask.distributed.Client>)`` - inject an
  existing client (production / tests).
* ``DaskDispatcher(scheduler="tcp://...")`` - connect lazily on first
  use.
* ``DaskDispatcher.local()`` - convenience factory that builds an
  in-process ``LocalCluster`` for development.

Note on serialization: knots may hold callables, Pydantic models, and
arbitrary user values.  Dask uses cloudpickle by default which handles
most cases.  If a particular knot fails to serialize, refactor it to
hold only picklable references - or use ``LocalDispatcher`` /
``ThreadDispatcher`` for that knot.

The cluster is the trust boundary; payloads are not signed.  Dask moves
knots, inputs and results as cloudpickles between the client, scheduler and
workers.  Anyone who can connect to the scheduler can already submit a task,
which is arbitrary code by design, so an HMAC on those pickles would stop no
one who could forge them.  Use Dask's TLS ``Security`` configuration and keep
the scheduler off untrusted networks.

Capacity is ``None``: how many tasks run at once is the cluster's worker
threads, owned by the Dask scheduler and liable to change mid-run
(adaptive scaling, workers joining or leaving), so the dispatcher declares
no number.

**Concurrency limits do not cross to the worker** (PIR-850).  The run's
``ConcurrencyLimits`` are enforced by the admission gate in the driver,
which meters every knot handed to this dispatcher.  A knot that starts an
inner run *on* a Dask worker -- a ``SubTapestry`` / ``LoopSubTapestry``
container (dispatched here like any knot; it holds no admission slot) or a
leaf that calls ``Tapestry.run`` itself -- does so with no
``ExecutionPlane`` in its context: that inner run is a root run, bounded
only by limits its own tapestry or request names, never by the enclosing
run's ``max_in_flight`` or group caps.
"""

from __future__ import annotations

import asyncio
import inspect
from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.optional_dependency import OptionalDependency
from pirn.core.result import Result
from pirn.engine.dispatchers.dispatcher import Dispatcher


class DaskDispatcher(Dispatcher):
    """Run knots on a Dask cluster.

    See the module docstring for capacity and for why an inner run on a Dask
    worker does not inherit the enclosing run's concurrency limits.
    """

    def __init__(self, client: Any = None, scheduler: str | None = None) -> None:
        if client is None and scheduler is None:
            raise TypeError("provide either client= or scheduler=")
        self._client = client
        self._scheduler = scheduler
        self._closed = False

    @classmethod
    def local(cls, **kwargs: Any) -> DaskDispatcher:
        """Build a dispatcher backed by an in-process LocalCluster."""
        distributed = OptionalDependency.require("dask.distributed", extra="dask")
        cluster = distributed.LocalCluster(**kwargs)
        return cls(client=distributed.Client(cluster, asynchronous=True))

    @property
    def name(self) -> str:
        return "DaskDispatcher"

    @property
    def capacity(self) -> int | None:
        """``None``: the Dask scheduler decides how many tasks run at once."""
        return None

    async def _ensure_client(self) -> Any:
        if self._client is None:
            distributed = OptionalDependency.require("dask.distributed", extra="dask")
            self._client = await distributed.Client(self._scheduler, asynchronous=True)
        return self._client

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        client = await self._ensure_client()
        # Submit a task that calls the knot and returns its Result.
        # Dask's Client.submit takes the function and its args; we wrap
        # the await in a sync helper so Dask workers don't need to run
        # an async loop.  The static method is referenced by qualified
        # name so cloudpickle can serialise it across worker boundaries.
        future = client.submit(DaskDispatcher._dask_run_knot, knot, dict(inputs))
        # Awaiting the future converts it from a Dask future to the
        # actual return value (or re-raises an exception).
        return (
            await asyncio.wrap_future(future) if not hasattr(future, "__await__") else await future
        )

    async def shutdown(self) -> None:
        """Close the Dask client; idempotent.

        Works for an asynchronous client (``close()`` returns an awaitable)
        and a synchronous one (``close()`` blocks and returns ``None``).
        """
        if self._closed or self._client is None:
            return
        self._closed = True
        closing = self._client.close()
        if inspect.isawaitable(closing):
            await closing

    @staticmethod
    def _dask_run_knot(knot: Knot, inputs: dict[str, Any]) -> Result[Any]:
        """Run a knot in a Dask worker process.

        Each worker has no event loop, so we spin one up via ``asyncio.run``
        for the duration of the knot call.  This mirrors ThreadDispatcher's
        approach.

        Implemented as ``@staticmethod`` rather than a free function so
        it lives on the dispatcher class while still being trivially
        cloudpickle-serialisable: cloudpickle pickles static methods by
        qualified name reference (``DaskDispatcher._dask_run_knot``),
        which the worker resolves via a normal import.
        """
        return asyncio.run(knot(inputs))
