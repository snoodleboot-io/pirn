"""Ray-backed dispatcher.

Submits each knot as a Ray remote task.  Workers run the knot in a
freshly-spun event loop (the same model as ThreadDispatcher and
DaskDispatcher).

Construction:

* ``RayDispatcher()`` — connects to or starts the local Ray instance
  on first use (``ray.init`` is called lazily).
* ``RayDispatcher(address="ray://...")`` — connect to a remote Ray
  cluster.

Caveats:

* Ray's serialization is more restrictive than Dask's.  Knots holding
  closures over local variables may not serialize.
* ``ray.get`` is blocking; we use ``asyncio.to_thread`` to await
  without blocking the dispatcher's event loop.
* Capacity is ``None``: how many tasks run at once is decided by the Ray
  cluster's resources and scheduler, which can change mid-run (autoscaling,
  other jobs), so the dispatcher declares no number.  Each in-flight
  ``ray.get`` also parks one thread of the event loop's default executor.
* **Concurrency limits do not cross to the worker** (PIR-850).  The run's
  ``ConcurrencyLimits`` are enforced by the admission gate in the driver,
  which meters every knot handed to this dispatcher.  A knot that starts an
  inner run *on* a Ray worker -- a ``SubTapestry`` / ``LoopSubTapestry``
  container (dispatched here like any knot; it holds no admission slot) or
  a leaf that calls ``Tapestry.run`` itself -- does so in a fresh
  interpreter with no ``ExecutionPlane``: that inner run is a root run,
  bounded only by limits its own tapestry or request names, never by the
  enclosing run's ``max_in_flight`` or group caps.
* **The cluster is the trust boundary; payloads are not signed.**  Ray moves
  knots, inputs and results as pickles through its own object store and
  RPC.  Anyone who can reach the cluster's head node can already submit a
  task, which is arbitrary code by design, so an HMAC on those pickles would
  stop no one who could forge them.  Keep the cluster on a private network
  and turn on Ray's TLS/authentication; do not expose its ports.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from types import ModuleType
from typing import Any

from pirn.core.knot import Knot
from pirn.core.optional_dependency import OptionalDependency
from pirn.core.result import Result
from pirn.engine.dispatchers.dispatcher import Dispatcher


class RayDispatcher(Dispatcher):
    """Run knots on a Ray cluster (or local Ray instance).

    See the module docstring for capacity and for why an inner run on a Ray
    worker does not inherit the enclosing run's concurrency limits.
    """

    def __init__(
        self,
        *,
        address: str | None = None,
        ray_module: ModuleType | None = None,
    ) -> None:
        self._address = address
        # ``ray_module`` is injected by tests; production passes None and
        # we import ray lazily.
        self._ray: ModuleType | None = ray_module
        self._initialized = False

    @property
    def name(self) -> str:
        return "RayDispatcher"

    @property
    def capacity(self) -> int | None:
        """``None``: the Ray cluster decides how many tasks run at once."""
        return None

    def _ensure_ray(self) -> ModuleType:
        if self._ray is not None:
            return self._ray
        ray = OptionalDependency.require("ray", extra="ray")
        self._ray = ray
        return ray

    def _ensure_init(self) -> None:
        if self._initialized:
            return
        ray = self._ensure_ray()
        if self._address is not None:
            ray.init(address=self._address, ignore_reinit_error=True)
        else:
            ray.init(ignore_reinit_error=True)
        self._initialized = True

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        self._ensure_init()
        ray = self._ensure_ray()

        # Build a remote function on demand.  In production we would
        # cache this per dispatcher instance, but the `@ray.remote`
        # decorator's result is also cached internally so the cost is
        # low.
        remote_fn = ray.remote(RayDispatcher._run_knot)
        ref = remote_fn.remote(knot, dict(inputs))

        # Bridge ray.get (blocking) to async via asyncio.to_thread.  The remote
        # function is ``_run_knot``, whose return value is the knot's ``Result``.
        outcome: Result[Any] = await asyncio.to_thread(ray.get, ref)
        return outcome

    @staticmethod
    def _run_knot(knot: Knot, inputs: dict[str, Any]) -> Result[Any]:
        """Run a knot in a Ray worker.

        A static method so the function Ray pickles by reference resolves
        through a normal import of this module, exactly like
        ``CeleryDispatcher._run_knot_sync``.
        """
        return asyncio.run(knot(inputs))

    async def shutdown(self) -> None:
        """Shut down the Ray runtime this dispatcher initialised; idempotent.

        A no-op when the dispatcher never dispatched (it never called
        ``ray.init``).
        """
        if self._initialized and self._ray is not None:
            await asyncio.to_thread(self._ray.shutdown)
            self._initialized = False
