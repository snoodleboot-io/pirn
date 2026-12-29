"""Every dispatcher honours the ``Dispatcher`` contract (PIR-850).

Pins three things the ticket found missing:

* the distributed dispatchers (Ray, Dask, Celery) subclass ``Dispatcher``, so
  code typed against the base -- ``MapAgent``'s ``isinstance`` guard, an
  ``ExecutionPlane`` -- accepts them;
* every dispatcher reports a ``capacity``, and ``ThreadDispatcher``'s default
  is declared and equals the size ``ThreadPoolExecutor`` would have picked;
* ``shutdown()`` has one shape everywhere: async and idempotent.

The distributed dispatchers are built over small fakes -- constructing one
never imports its extra, which is also what keeps
``scripts/check_install_isolation.py`` green.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest

import pirn.engine.dispatchers as dispatchers_package
from pirn.core.knot import Knot
from pirn.core.result import Result
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher
from pirn.engine.dispatchers.dask_dispatcher import DaskDispatcher
from pirn.engine.dispatchers.dispatcher import Dispatcher
from pirn.engine.dispatchers.local_dispatcher import LocalDispatcher
from pirn.engine.dispatchers.ray_dispatcher import RayDispatcher
from pirn.engine.dispatchers.thread_dispatcher import ThreadDispatcher


class _FakeRayModule:
    def __init__(self) -> None:
        self.shutdown_calls = 0

    def shutdown(self) -> None:
        self.shutdown_calls += 1


class _FakeAsyncDaskClient:
    def __init__(self) -> None:
        self.close_calls = 0

    async def close(self) -> None:
        self.close_calls += 1


class _FakeSyncDaskClient:
    def __init__(self) -> None:
        self.close_calls = 0

    def close(self) -> None:
        self.close_calls += 1


class _FakeCeleryApp:
    """An injected app.  It has no ``close``: shutdown must not touch it."""

    def __init__(self) -> None:
        self.conf: dict[str, Any] = {}


class _Bare(Dispatcher):
    """Overrides nothing, to observe the base class's own behaviour."""


class _Named(Dispatcher):
    @property
    def name(self) -> str:
        return "Named"

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        raise AssertionError("not dispatched in these tests")


def _shipped_dispatcher_classes() -> list[type[Dispatcher]]:
    """Every ``*Dispatcher`` class defined in ``pirn.engine.dispatchers``."""
    found: list[type[Dispatcher]] = []
    for module_info in pkgutil.iter_modules(dispatchers_package.__path__):
        module = importlib.import_module(f"{dispatchers_package.__name__}.{module_info.name}")
        for _, member in inspect.getmembers(module, inspect.isclass):
            if member.__module__ == module.__name__ and member.__name__.endswith("Dispatcher"):
                found.append(member)
    return found


# ------------------------------------------------------------ subclassing


@pytest.mark.parametrize(
    "cls", [LocalDispatcher, ThreadDispatcher, RayDispatcher, DaskDispatcher, CeleryDispatcher]
)
def test_every_built_in_dispatcher_subclasses_dispatcher(cls: type) -> None:
    assert issubclass(cls, Dispatcher)


def test_the_package_ships_no_dispatcher_outside_the_contract() -> None:
    # Arrange
    shipped = _shipped_dispatcher_classes()
    concrete = [cls for cls in shipped if cls is not Dispatcher]

    # Assert: found by walking the package, not by a hand-kept list.
    assert {cls.__name__ for cls in concrete} == {
        "LocalDispatcher",
        "ThreadDispatcher",
        "RayDispatcher",
        "DaskDispatcher",
        "CeleryDispatcher",
    }
    for cls in concrete:
        assert issubclass(cls, Dispatcher), cls.__name__
        # The members the base leaves abstract are overridden.
        for member in ("name", "capacity", "dispatch"):
            assert cls.__dict__.get(member) is not None, f"{cls.__name__}.{member}"


@pytest.mark.parametrize(
    "dispatcher",
    [
        pytest.param(RayDispatcher(ray_module=_FakeRayModule()), id="ray"),  # pyright: ignore[reportArgumentType]  # fake stands in for the real client
        pytest.param(DaskDispatcher(client=_FakeAsyncDaskClient()), id="dask"),
        pytest.param(CeleryDispatcher(app=_FakeCeleryApp(), allow_unsigned=True), id="celery"),  # pyright: ignore[reportArgumentType]  # fake stands in for the real client
    ],
)
def test_a_distributed_dispatcher_is_a_dispatcher_instance(dispatcher: Dispatcher) -> None:
    assert isinstance(dispatcher, Dispatcher)


# ------------------------------------------------------------ base class


def test_the_base_capacity_must_be_overridden() -> None:
    with pytest.raises(NotImplementedError, match="_Bare must implement capacity"):
        _ = _Bare().capacity


def test_a_subclass_that_forgets_capacity_fails_loudly() -> None:
    with pytest.raises(NotImplementedError, match="_Named must implement capacity"):
        _ = _Named().capacity


async def test_the_base_shutdown_is_a_no_op() -> None:
    # Act / Assert: owns nothing, so nothing to release -- twice.
    await _Bare().shutdown()
    await _Bare().shutdown()


# ------------------------------------------------------------ capacity


def test_local_dispatcher_capacity_is_none() -> None:
    assert LocalDispatcher().capacity is None


async def test_thread_dispatcher_capacity_is_its_declared_max_workers() -> None:
    dispatcher = ThreadDispatcher(max_workers=5)
    try:
        assert dispatcher.max_workers == 5
        assert dispatcher.capacity == 5
        assert dispatcher._executor._max_workers == 5
    finally:
        await dispatcher.shutdown()


async def test_thread_dispatcher_default_matches_thread_pool_executor_default() -> None:
    # Arrange: the size concurrent.futures picks for max_workers=None on this
    # interpreter -- the implicit cap PIR-850 found.
    reference = ThreadPoolExecutor()
    try:
        executor_default = reference._max_workers
    finally:
        reference.shutdown()

    # Act
    dispatcher = ThreadDispatcher()

    # Assert: same number, now declared and readable.
    try:
        assert ThreadDispatcher.default_max_workers() == executor_default
        assert dispatcher.max_workers == executor_default
        assert dispatcher.capacity == executor_default
        assert dispatcher._executor._max_workers == executor_default
    finally:
        await dispatcher.shutdown()


@pytest.mark.parametrize("bad", ["4", 2.0, True])
def test_thread_dispatcher_rejects_a_non_int_max_workers(bad: Any) -> None:
    with pytest.raises(TypeError, match="max_workers must be an int or None"):
        ThreadDispatcher(max_workers=bad)


@pytest.mark.parametrize("bad", [0, -1])
def test_thread_dispatcher_rejects_a_max_workers_below_one(bad: int) -> None:
    with pytest.raises(ValueError, match="max_workers must be at least 1"):
        ThreadDispatcher(max_workers=bad)


@pytest.mark.parametrize(
    "dispatcher",
    [
        pytest.param(RayDispatcher(ray_module=_FakeRayModule()), id="ray"),  # pyright: ignore[reportArgumentType]  # fake stands in for the real client
        pytest.param(DaskDispatcher(client=_FakeAsyncDaskClient()), id="dask"),
        pytest.param(CeleryDispatcher(app=_FakeCeleryApp(), allow_unsigned=True), id="celery"),  # pyright: ignore[reportArgumentType]  # fake stands in for the real client
    ],
)
def test_a_distributed_dispatcher_declares_no_capacity(dispatcher: Dispatcher) -> None:
    # The cluster decides, and can resize mid-run: no invented number.
    assert dispatcher.capacity is None


# ------------------------------------------------------------ shutdown


async def test_thread_dispatcher_shutdown_is_async_and_idempotent() -> None:
    dispatcher = ThreadDispatcher(max_workers=1)
    await dispatcher.shutdown()
    await dispatcher.shutdown(wait=False)
    with pytest.raises(RuntimeError):
        dispatcher._executor.submit(int)  # the pool really is shut down


async def test_ray_dispatcher_shutdown_is_a_no_op_before_any_dispatch() -> None:
    fake = _FakeRayModule()
    dispatcher = RayDispatcher(ray_module=fake)  # pyright: ignore[reportArgumentType]  # fake stands in for the real client
    await dispatcher.shutdown()
    assert fake.shutdown_calls == 0


async def test_dask_dispatcher_closes_an_async_client_once() -> None:
    client = _FakeAsyncDaskClient()
    dispatcher = DaskDispatcher(client=client)
    await dispatcher.shutdown()
    await dispatcher.shutdown()
    assert client.close_calls == 1


async def test_dask_dispatcher_closes_a_sync_client() -> None:
    client = _FakeSyncDaskClient()
    dispatcher = DaskDispatcher(client=client)
    await dispatcher.shutdown()
    assert client.close_calls == 1


async def test_celery_dispatcher_leaves_an_injected_app_open() -> None:
    # _FakeCeleryApp has no close(): touching it would raise.
    await CeleryDispatcher(app=_FakeCeleryApp(), allow_unsigned=True).shutdown()  # pyright: ignore[reportArgumentType]  # fake stands in for the real client


async def test_celery_dispatcher_closes_the_app_it_built() -> None:
    pytest.importorskip("celery")
    dispatcher = CeleryDispatcher(broker_url="memory://", allow_unsigned=True)
    app = dispatcher._ensure_app()
    closed: list[bool] = []
    app.close = lambda: closed.append(True)

    await dispatcher.shutdown()
    await dispatcher.shutdown()

    assert closed == [True]
