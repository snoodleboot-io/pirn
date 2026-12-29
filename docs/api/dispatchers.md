# Dispatchers

The dispatcher protocol and all built-in implementations.

Every dispatcher, in-process or distributed, subclasses `Dispatcher` and implements the same contract: `name`, `async dispatch(knot, inputs)`, `capacity`, `dispatcher_for_container(knot)` and `async shutdown()`. Switch between them at `Tapestry` construction time or per-run — no pipeline code changes required.

## Capacity and concurrency limits

`Dispatcher.capacity` is how many knots the dispatcher itself can run at once: an `int` it enforces, or `None` when it has no cap of its own or the number is decided by a remote cluster. It is a second ceiling under the run's `ConcurrencyLimits`; the effective one is the smaller.

| Dispatcher | `capacity` | Where the number comes from |
|---|---|---|
| `LocalDispatcher` | `None` | No slots. Sync `@KnotFactory.knot`s are offloaded to the event loop's default executor, which caps them at `min(32, cpus + 4)` unless replaced. |
| `ThreadDispatcher` | `max_workers` | Declared. `ThreadDispatcher()` resolves it to `ThreadDispatcher.default_max_workers()`, the size `ThreadPoolExecutor` would pick: `min(32, cpus + 4)`. |
| `RayDispatcher` | `None` | The Ray cluster's resources and scheduler. |
| `DaskDispatcher` | `None` | The Dask workers' threads, owned by the scheduler. |
| `CeleryDispatcher` | `None` | The Celery workers' `--concurrency`. |

!!! warning "Limits do not cross to remote workers"
    `ConcurrencyLimits` are enforced by the admission gate in the driver process. It meters every knot the engine hands to `RayDispatcher`, `DaskDispatcher` or `CeleryDispatcher`, but it does not travel with a knot. A `SubTapestry` or `LoopSubTapestry` dispatched to one of them runs its inner run on the worker as a root run, unmetered by the enclosing `max_in_flight` and group caps; so does a leaf that calls `Tapestry.run` on a worker. See [Execution model](../architecture/execution-model.md) for the details and the designs that would close the gap.

Call `await dispatcher.shutdown()` when you are done with a dispatcher you built: it releases the pool, client or runtime it owns, and is safe to call twice. A `Tapestry` never shuts down its dispatcher for you.

---

## Dispatcher protocol

::: pirn.engine.dispatchers.dispatcher.Dispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

---

## LocalDispatcher

Runs knots in the current event loop. The default.

::: pirn.engine.dispatchers.local_dispatcher.LocalDispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

---

## ThreadDispatcher

Offloads each knot to a global thread pool. Useful for CPU-bound or sync-heavy work that should not block the event loop.

::: pirn.engine.dispatchers.thread_dispatcher.ThreadDispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

### Example

```python
from pirn.tapestry import Tapestry
from pirn.engine.dispatchers.thread_dispatcher import ThreadDispatcher

dispatcher = ThreadDispatcher(max_workers=8)
assert dispatcher.capacity == 8

with Tapestry(dispatcher=dispatcher) as t:
    ...

await dispatcher.shutdown()
```

---

## CeleryDispatcher (`pirn-core[celery]`)

Submits each knot through Celery for distributed execution.

::: pirn.engine.dispatchers.celery_dispatcher.CeleryDispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

### Setup

```python
# Worker side — in Celery worker init module
from celery import Celery
from pirn.backends.signer import Signer
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher

app = Celery("pirn", broker="redis://localhost:6379/0")
CeleryDispatcher.register_worker_task(app, signer=Signer.from_env())

# Driver side
from pirn.backends.signer import Signer
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher
from pirn.tapestry import Tapestry

dispatcher = CeleryDispatcher(
    broker_url="redis://localhost:6379/0",
    backend_url="redis://localhost:6379/1",
    signer=Signer.from_env(),
)
with Tapestry(dispatcher=dispatcher) as t:
    ...
```

!!! danger "Tasks and results are signed pickles"
    Knots and their inputs travel to workers, and results come back, as pickles through the broker and result backend. Unpickling a message someone else wrote is remote code execution, so `signer=` is required on both sides: the driver and every worker must load the same key (`Signer.from_env()` reads `PIRN_SIGNING_KEY`). The dispatcher registers a `SignedCelerySerializer` and sets `task_serializer`, `result_serializer`, `accept_content` and `result_accept_content` to it, so an unsigned or plain-pickle message is refused before it is decoded. `allow_unsigned=True` (with `PIRN_ALLOW_UNSIGNED=1`) falls back to plain pickle and logs a warning; use it only with a broker nobody else can reach.

!!! warning "Celery uses pickle"
    Knots must be pickle-serializable. Classes defined at module scope serialize reliably. Lambdas in `selector`, `predicate`, or `combine` arguments require `cloudpickle` (use Dask/Ray instead) or explicit module-scope definitions.

---

## DaskDispatcher (`pirn-core[dask]`)

::: pirn.engine.dispatchers.dask_dispatcher.DaskDispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

### Example

```python
from dask.distributed import Client
from pirn.engine.dispatchers.dask_dispatcher import DaskDispatcher

client = Client("tcp://scheduler:8786")
dispatcher = DaskDispatcher(client=client)

with Tapestry(dispatcher=dispatcher) as t:
    ...
```

Dask uses `cloudpickle` — handles lambdas and locally-defined functions. Workers must have `pirn` importable.

---

## RayDispatcher (`pirn-core[ray]`)

::: pirn.engine.dispatchers.ray_dispatcher.RayDispatcher
    options:
      show_source: false
      members_order: source
      heading_level: 3

### Example

```python
import ray
from pirn.engine.dispatchers.ray_dispatcher import RayDispatcher

ray.init(address="ray://head:10001")
dispatcher = RayDispatcher()

with Tapestry(dispatcher=dispatcher) as t:
    ...
```
