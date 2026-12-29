# Deployment

This guide covers sizing guidance for different deployment scales, connection pool tuning, and operational considerations for running pirn in production.

---

## Postgres connection pool

`asyncpg` creates a connection pool that is shared by all concurrent `tapestry.run()` calls within a process. Tune it based on your concurrency level and the Postgres server's `max_connections`.

```python
import asyncpg
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.postgres.postgres_store import PostgresStore

pool = await asyncpg.create_pool(
    dsn,
    min_size=5,
    max_size=20,           # scale to your concurrency
    command_timeout=30,    # seconds before a query is killed
)

t = Tapestry(
    store=PostgresStore(pool=pool),
    history=PostgresHistory(pool=pool),
)
```

### Pool sizing table

| Scenario | min_size | max_size | Notes |
|----------|----------|----------|-------|
| Single-process, low concurrency | 2 | 5 | CI, dev, notebooks |
| Single-process, high concurrency | 5 | 20 | Async workers, batch jobs |
| Multi-process (e.g. Celery workers) | 2 | 10 per process | Multiply by worker count |
| Read-heavy analytics | 5 | 30 | Lineage queries are cheap |

**Rule of thumb:** `max_size` should not exceed `(postgres max_connections / number of app processes) × 0.8`. The default Postgres `max_connections` is 100. With 4 app processes: `max_size = (100 / 4) × 0.8 = 20`.

### When to tune up

- `asyncpg.TooManyConnectionsError` in logs → increase `max_size` or add PgBouncer in front.
- Pool acquire latency > 5 ms under load → increase `min_size` so warm connections are always available.

### When to tune down

- Postgres reports `too many connections` even at idle → decrease `min_size`.
- Memory pressure on the DB host → each connection uses ~5 MB; lower `max_size` across all clients.

---

## SQLite sizing

SQLite's single-writer model means all `record_run` calls are serialised. For single-process deployments this is fine — the batched `executemany` in `SQLiteHistory` sustains approximately 5,000 lineage writes/second in WAL mode.

Enable WAL mode for best performance:

```python
import sqlite3
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.backends.sqlite.sqlite_store import SQLiteStore

conn = sqlite3.connect("pirn.db")
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=NORMAL")  # faster; still crash-safe

history = SQLiteHistory(connection=conn)
store = SQLiteStore(connection=conn)
```

For multi-process deployments (multiple workers writing concurrently), switch to `PostgresHistory`.

---

## ValKey / Glide client

`valkey-glide` uses a single multiplexed connection per client instance. There is no pool to configure; the client handles concurrent requests via pipelining. Configure the connection at construction:

```python
from glide import GlideClient, GlideClientConfiguration, NodeAddress

config = GlideClientConfiguration(
    [NodeAddress(host="localhost", port=6379)],
    request_timeout=250,    # ms; default is 250
)
client = await GlideClient.create(config)
```

For Redis Cluster deployments, use `GlideClusterClient` instead.

---

## S3 / MinIO

`S3DataStore` uses `aiobotocore`, which manages its own connection pool via `aiohttp`. The default pool size is 10 connections per session. For high-throughput scenarios (>100 concurrent puts), consider:

- Sharding across multiple buckets by hash prefix.
- Tuning `aiohttp.ClientSession` connector limits.
- Using multipart upload for large values (configured via `multipart_threshold` in the store constructor).

---

## Distributed dispatchers

`RayDispatcher`, `DaskDispatcher` and `CeleryDispatcher` report `capacity` as `None`: the cluster, not pirn, decides how many knots run at once. Size the cluster for the throughput you want, and use `ConcurrencyLimits` on the run to cap what the driver sends.

Those limits stop at the process boundary. A `SubTapestry`, `LoopSubTapestry` or agent-as-tool knot that runs on a remote worker starts its inner run there as a root run, outside the enclosing run's `max_in_flight` and group caps. Name `concurrency=` on the inner tapestry if that inner run needs a cap of its own; see [Execution model](../architecture/execution-model.md).

### Celery workers

Each Celery worker process is a separate Python interpreter. Ensure:

- `pirn` and all knot packages are importable on the worker.
- The worker registers the task with the same `Signer` as the driver. Tasks and results are pickles that pass through the broker; `register_worker_task(app, signer=...)` makes the worker accept only HMAC-signed messages and refuse anything else before unpickling it.
- Knot classes are defined at module scope so they are pickle-serializable across processes.

```python
from celery import Celery
from pirn.backends.signer import Signer
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher

app = Celery("pirn", broker="redis://localhost:6379/0")
CeleryDispatcher.register_worker_task(app, signer=Signer.from_env())  # PIRN_SIGNING_KEY
```

Dask and Ray move pickles over their own cluster channels and are not signed: anyone who can reach the scheduler or head node can already submit arbitrary code as a task. Keep those clusters on a private network with their TLS and authentication turned on.

Worker count: start with `(CPU cores × 2) + 1` for IO-bound pipelines. For CPU-bound knots, use `prefork` concurrency equal to core count.

### Dask

Use `DaskDispatcher` for in-process or cluster Dask:

```python
from dask.distributed import Client
from pirn.engine.dispatchers.dask_dispatcher import DaskDispatcher

client = Client("tcp://scheduler:8786")
dispatcher = DaskDispatcher(client=client)

t = Tapestry(dispatcher=dispatcher)
```

Dask uses `cloudpickle` for serialisation — handles lambdas and locally-defined functions. Workers must have `pirn` importable.

### Ray

```python
import ray
from pirn.engine.dispatchers.ray_dispatcher import RayDispatcher

ray.init(address="ray://head:10001")
dispatcher = RayDispatcher()

t = Tapestry(dispatcher=dispatcher)
```

Ray also uses `cloudpickle`. Knots that are remote tasks must be importable on Ray workers.

---

## Deployment patterns

### Scheduled batch (cron)

Single host, SQLite, no infrastructure:

```python
# run.py — invoked by cron
import asyncio
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.backends.sqlite.sqlite_store import SQLiteStore
from pirn.backends.local_disk_data_store import LocalDiskDataStore

async def main():
    t = Tapestry(
        store=SQLiteStore("pirn.db"),
        history=SQLiteHistory("pirn.db"),
        data_store=LocalDiskDataStore("./pirn-data"),
    )
    # ... build tapestry, run ...

asyncio.run(main())
```

### Always-on service (webhook trigger)

```python
import uvicorn
from pirn.tapestry import Tapestry
from pirn.triggers.webhook_trigger import WebhookTrigger

trigger = WebhookTrigger(path="/run")
# trigger.app is a Starlette ASGI app

# WebhookTrigger's built-in auth is opt-in (auth_token= parameter).
# For defence-in-depth, also place an authenticating proxy in front.
uvicorn.run(trigger.app, host="127.0.0.1", port=8080)
```

!!! warning "Enable WebhookTrigger authentication"
    Pass `auth_token=` to `WebhookTrigger` to enable built-in HMAC token verification. For defence-in-depth, also place an authenticating reverse proxy in front before exposing it to any network. See [docs/webhook-trigger-auth.md](../webhook-trigger-auth.md) for full details.

### Event-driven (Kafka trigger)

```python
from pirn.triggers.trigger import Trigger
from pirn.triggers.kafka_trigger import KafkaTrigger

trigger = KafkaTrigger(
    topic="orders",
    bootstrap_servers="kafka:9092",
    group_id="pirn-worker",
)

await trigger.run_forever(tapestry, on_result=handle_result)
```

### Streaming ETL

```python
from pirn.streaming.file_tail_source import FileTailSource
from pirn.streaming.streaming_source import StreamingSource

source = FileTailSource("/var/log/app.log", parameter_name="line")
await source.run_stream(tapestry, on_result=handle)
```

---

## Health checks

Use `tapestry.check()` to validate the tapestry structure before starting a service:

```bash
tapestry-check pipeline.yaml --known-callables registry:REGISTRY
```

This checks for cycles, unresolved callable references, and missing parameters without executing the pipeline.

---

**See also:** [Backends](backends.md), [Observability](observability.md)
