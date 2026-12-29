"""Celery-backed dispatcher.

Submits each knot through a Celery app's ``send_task``.  The Celery
worker process must have registered the ``pirn.run_knot`` task and
have ``pirn`` itself importable; that's a one-time setup in the worker
init.

Unlike Dask and Ray (which can serialize most Python objects via
cloudpickle), Celery's default serializer is JSON.  Knots aren't
JSON-serializable, so tasks and results travel as pickles — through a
broker and a result backend that other parties may be able to write to.
Unpickling a message from there is a remote-code-execution sink, so the
dispatcher signs them: with ``signer=`` it registers a
:class:`~pirn.engine.dispatchers.signed_celery_serializer.SignedCelerySerializer`
and configures the app to send *and accept only* HMAC-signed pickles.
Workers must do the same: call :meth:`CeleryDispatcher.register_worker_task`
with the same signer.  ``allow_unsigned=True`` (with
``PIRN_ALLOW_UNSIGNED=1``) uses plain pickle and logs a warning naming the
risk; it is for a broker nobody else can reach.

Construction:

* ``CeleryDispatcher(app=<celery.Celery>, signer=...)`` - inject an app;
  the dispatcher sets its serializer and accept-content settings.
* ``CeleryDispatcher(broker_url="...", backend_url="...", signer=...)`` -
  build one lazily.

Capacity is ``None``: how many tasks run at once is the sum of the
workers' ``--concurrency`` settings, which live in other processes and
change as workers start and stop, so the dispatcher declares no number.
Each in-flight ``AsyncResult.get`` also parks one thread of the event
loop's default executor.

**Concurrency limits do not cross to the worker** (PIR-850).  The run's
``ConcurrencyLimits`` are enforced by the admission gate in the driver,
which meters every knot handed to this dispatcher.  A knot that starts an
inner run *on* a Celery worker -- a ``SubTapestry`` / ``LoopSubTapestry``
container (dispatched here like any knot; it holds no admission slot) or a
leaf that calls ``Tapestry.run`` itself -- does so in a separate process
with no ``ExecutionPlane``: that inner run is a root run, bounded only by
limits its own tapestry or request names, never by the enclosing run's
``max_in_flight`` or group caps.
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import TYPE_CHECKING, Any

from pirn.backends.signer import Signer
from pirn.backends.signing_requirement import SigningRequirement
from pirn.core.knot import Knot
from pirn.core.optional_dependency import OptionalDependency
from pirn.core.result import Result
from pirn.engine.dispatchers.dispatcher import Dispatcher
from pirn.engine.dispatchers.signed_celery_serializer import SignedCelerySerializer

if TYPE_CHECKING:
    from celery import Celery


class CeleryDispatcher(Dispatcher):
    """Run knots on Celery workers.

    See the module docstring for capacity and for why an inner run on a
    Celery worker does not inherit the enclosing run's concurrency limits.
    """

    _task_name = "pirn.run_knot"

    def __init__(
        self,
        *,
        app: Celery | None = None,
        broker_url: str | None = None,
        backend_url: str | None = None,
        signer: Signer | None = None,
        allow_unsigned: bool = False,
    ) -> None:
        """Initialise the dispatcher.

        Args:
            app: An existing Celery app; its serializer settings are
                overwritten to match ``signer``.
            broker_url: Broker to build an app for lazily, when ``app`` is
                not given.
            backend_url: Result backend for that app; defaults to the broker.
            signer: Signs every task and verifies every result before it is
                unpickled.  Required unless ``allow_unsigned=True``.
            allow_unsigned: Use plain pickle.  Requires
                ``PIRN_ALLOW_UNSIGNED=1`` and logs a warning.

        Raises:
            TypeError: If neither ``app`` nor ``broker_url`` is given.
            ValueError: If signing is not configured (see
                :class:`~pirn.backends.signing_requirement.SigningRequirement`).
        """
        if app is None and broker_url is None:
            raise TypeError("provide either app= or broker_url=")
        CeleryDispatcher._require_signing(signer, allow_unsigned)
        self._signer = signer
        self._app: Celery | None = app
        self._broker_url = broker_url
        self._backend_url = backend_url
        # Only an app this dispatcher built is its to close; an injected one
        # belongs to the caller.
        self._owns_app = False
        if app is not None:
            CeleryDispatcher._configure_serializer(app, signer)

    @property
    def name(self) -> str:
        return "CeleryDispatcher"

    @property
    def capacity(self) -> int | None:
        """``None``: the Celery workers' own concurrency decides."""
        return None

    async def shutdown(self) -> None:
        """Close the Celery app this dispatcher built; idempotent.

        An app passed in as ``app=`` is left open: the caller owns it.
        """
        if self._owns_app and self._app is not None:
            app = self._app
            self._app = None
            self._owns_app = False
            await asyncio.to_thread(app.close)

    def _ensure_app(self) -> Celery:
        if self._app is None:
            celery = OptionalDependency.require("celery", extra="celery")
            app: Celery = celery.Celery(
                "pirn",
                broker=self._broker_url,
                backend=self._backend_url or self._broker_url,
            )
            CeleryDispatcher._configure_serializer(app, self._signer)
            self._app = app
            self._owns_app = True
        return self._app

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        app = self._ensure_app()
        async_result = app.send_task(
            self._task_name,
            args=(knot, dict(inputs)),
        )
        # Celery's get() is blocking; bridge to async.  The worker task is
        # ``_run_knot_sync``, whose return value is the knot's ``Result``.
        outcome: Result[Any] = await asyncio.to_thread(async_result.get)
        return outcome

    @staticmethod
    def _run_knot_sync(knot: Knot, inputs: dict[str, Any]) -> Result[Any]:
        """Worker-side entry point that runs a knot synchronously.

        Celery worker processes have no event loop, so we spin one up
        via ``asyncio.run``.  Implemented as ``@staticmethod`` so it
        belongs to the dispatcher class while remaining picklable: the
        Celery worker resolves it by qualified name through a normal
        import of ``pirn.engine.dispatchers.celery_dispatcher``.
        """
        return asyncio.run(knot(inputs))

    @classmethod
    def register_worker_task(
        cls, app: Celery, *, signer: Signer | None = None, allow_unsigned: bool = False
    ) -> None:
        """Register the ``pirn.run_knot`` task on a Celery app.

        Call this from the Celery worker's startup code so workers know
        how to run knots.  Pass the driver's signer: the worker then accepts
        only signed task messages and signs its results.

        Raises:
            ValueError: If signing is not configured (see
                :class:`~pirn.backends.signing_requirement.SigningRequirement`).
        """
        cls._require_signing(signer, allow_unsigned)
        cls._configure_serializer(app, signer)
        app.task(name=cls._task_name)(cls._run_knot_sync)

    @staticmethod
    def _require_signing(signer: Signer | None, allow_unsigned: bool) -> None:
        SigningRequirement.enforce(
            "CeleryDispatcher",
            signer=signer,
            allow_unsigned=allow_unsigned,
            sink="pickle.loads of broker messages",
        )

    @staticmethod
    def _configure_serializer(app: Celery, signer: Signer | None) -> None:
        """Make *app* send and accept signed pickle, or plain pickle when unsigned."""
        if signer is not None:
            SignedCelerySerializer(signer).install(app)
            return
        app.conf.update(
            task_serializer="pickle",
            result_serializer="pickle",
            accept_content=["pickle"],
            result_accept_content=["pickle"],
        )
