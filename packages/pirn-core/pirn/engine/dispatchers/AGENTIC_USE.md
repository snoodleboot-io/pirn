`pirn.engine.dispatchers` controls where each knot's `process()` call executes — it does not change what a knot does, only the thread, process, or remote worker it runs on.

---

## Mental model

Every dispatcher subclasses `Dispatcher` and implements `name`, `async dispatch(knot, inputs) -> Result` and `capacity` (the number of knots it can run at once, or `None` when it has no cap or a cluster decides). `dispatcher_for_container(knot)` and `async shutdown()` have defaults. The engine calls `dispatch` for every admitted knot. Swapping the dispatcher changes the execution substrate for the entire tapestry. Pass a dispatcher to `Tapestry(dispatcher=...)`.

The default is `LocalDispatcher` — everything runs on the current event loop. The others trade off latency, throughput, setup complexity, and serialisation requirements.

---

## Source map

```
pirn/engine/dispatchers/
├── dispatcher.py          Dispatcher          — interface: name, capacity, async dispatch, dispatcher_for_container, async shutdown
├── local_dispatcher.py    LocalDispatcher     — current event loop; default; zero overhead
├── thread_dispatcher.py   ThreadDispatcher    — own ThreadPoolExecutor of max_workers; good for blocking I/O knots
├── dask_dispatcher.py     DaskDispatcher      — Dask cluster; good for CPU-bound data workloads
├── ray_dispatcher.py      RayDispatcher       — Ray cluster; good for GPU/ML workloads and large fan-outs
└── celery_dispatcher.py   CeleryDispatcher    — Celery workers; good for long-running tasks with retries
```

---

## Choosing a dispatcher

| Dispatcher | Best for | Requires | Trade-off |
|---|---|---|---|
| `LocalDispatcher` | Pure async knots, fast I/O, dev/test | nothing | Single-process; blocking knots stall the event loop |
| `ThreadDispatcher` | Blocking I/O (DB calls, file I/O, sync SDKs) | nothing | Thread pool overhead; GIL limits CPU parallelism |
| `DaskDispatcher` | CPU-bound data transforms, large collections | `pirn-core[dask]` | Cluster setup; values must be serialisable by cloudpickle |
| `RayDispatcher` | GPU/ML workloads, actor-based fan-out | `pirn-core[ray]` | Cluster setup; object store serialisation |
| `CeleryDispatcher` | Long-running tasks, retries, distributed queues | `pirn-core[celery]` + broker | Broker setup; knots must be registered on workers |

---

## Canonical pattern

### Thread pool for blocking I/O knots

```python
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry
from pirn.engine.dispatchers.thread_dispatcher import ThreadDispatcher

with Tapestry(dispatcher=ThreadDispatcher(max_workers=16)) as t:
    ...

result = await t.run(RunRequest())
```

### Dask for distributed data transforms

```python
from dask.distributed import Client
from pirn.engine.dispatchers.dask_dispatcher import DaskDispatcher

client = Client("tcp://scheduler:8786")
dispatcher = DaskDispatcher(client=client)

with Tapestry(dispatcher=dispatcher) as t:
    ...
```

### Ray for ML/GPU workloads

```python
import ray
from pirn.engine.dispatchers.ray_dispatcher import RayDispatcher

ray.init()
dispatcher = RayDispatcher()

with Tapestry(dispatcher=dispatcher) as t:
    ...
```

### Celery for long-running distributed tasks

```python
from celery import Celery
from pirn.backends.signer import Signer
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher

signer = Signer.from_env()   # PIRN_SIGNING_KEY; the same key on driver and workers
app = Celery("pirn", broker="redis://localhost/0")
CeleryDispatcher.register_worker_task(app, signer=signer)   # call once at worker startup

dispatcher = CeleryDispatcher(app=app, signer=signer)
with Tapestry(dispatcher=dispatcher) as t:
    ...
```

---

## Anti-patterns

### Using `LocalDispatcher` with blocking knots

Blocking calls (synchronous DB queries, file I/O, `time.sleep`) inside `process()` stall the entire event loop when using `LocalDispatcher`. Switch to `ThreadDispatcher` or make the knot fully async.

### Assuming dispatchers share state

Each dispatcher submits work independently. Knots that write to shared in-process state (class variables, module globals) are not safe under `ThreadDispatcher`, `DaskDispatcher`, or `RayDispatcher`. Use knot outputs and lineage to pass state instead.

### Forgetting to register knots for `CeleryDispatcher`

`CeleryDispatcher` requires `CeleryDispatcher.register_worker_task(app, signer=...)` to run on every Celery worker process at startup. Without it, workers cannot deserialise and execute knots — tasks will fail silently with a `KeyError`.

### Running Celery without a signer

Tasks and results are pickles that cross the broker. `CeleryDispatcher` and `register_worker_task` raise `ValueError` without `signer=`; both sides must use the same key, or the worker refuses every message. `allow_unsigned=True` needs `PIRN_ALLOW_UNSIGNED=1` and logs a remote-code-execution warning — dev and single-tenant test brokers only. Dask and Ray are not signed: their cluster is the trust boundary, so keep it private.

---

## Constraints and gotchas

- **All dispatchers receive serialised inputs.** Values passed between knots must be serialisable by the dispatcher's backend (cloudpickle for Dask/Ray, Celery's serialiser for Celery). `PirnOpaqueValue` subclasses are serialised by identity — safe, but opaque.
- **`ThreadDispatcher()` declares its pool size.** `max_workers=None` resolves at construction to `ThreadDispatcher.default_max_workers()` — `ThreadPoolExecutor`'s own default, `min(32, cpus + 4)` — and `dispatcher.max_workers` / `dispatcher.capacity` report it. At most that many knots run at once, whatever `ConcurrencyLimits` allow.
- **`ConcurrencyLimits` do not cross to Ray, Dask or Celery workers.** The admission gate lives in the driver and meters every knot it dispatches; an inner run started *on* a remote worker (a `SubTapestry`/`LoopSubTapestry` container shipped there, or a knot calling `Tapestry.run`) is a root run, outside the enclosing `max_in_flight` and group caps.
- **Release what you build.** `await dispatcher.shutdown()` frees a dispatcher's pool, client or runtime; it is idempotent, and a `Tapestry` never calls it for you.
- **`DaskDispatcher` without a `client` argument** connects to a locally spawned scheduler. Pass `client=Client(...)` for production clusters.
- **`RayDispatcher` calls `ray.init(ignore_reinit_error=True)` on first dispatch** (with `address=` when given), so an existing runtime is reused.
- **Dispatcher is tapestry-level, not knot-level.** All knots in a tapestry use the same dispatcher. To mix (e.g. most knots async, one CPU-bound), use `SubTapestry` with a different dispatcher on the inner tapestry. **Exception — agent-as-tool workloads:** a dispatcher on an *inner* tapestry is unsafe when the subtree runs agents-as-tools, because it crosses the `RunNesting` frame and `AgentToolPolicy` binds and silently defeats the depth/cycle/budget guards; set a `ThreadDispatcher` on the *outer* `Tapestry` instead. See [Concurrency and Dispatchers](../../../../../docs/guides/agentic-loops.md#concurrency-and-dispatchers).

---

## Quick reference

| Task | How |
|------|-----|
| Default (async, single process) | `Tapestry()` — `LocalDispatcher` is implicit |
| Blocking I/O knots | `Tapestry(dispatcher=ThreadDispatcher(max_workers=N))` |
| Dask cluster | `Tapestry(dispatcher=DaskDispatcher(client=Client(...)))` |
| Ray cluster | `Tapestry(dispatcher=RayDispatcher())` |
| Celery workers | `Tapestry(dispatcher=CeleryDispatcher(app=celery_app, signer=Signer.from_env()))` |
| Mixed dispatchers | use `SubTapestry` with a different `dispatcher=` on the inner tapestry |

---

*See also: [pirn AGENTIC_USE.md](../../../AGENTIC_USE.md)*
