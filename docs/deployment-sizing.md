# Deployment sizing

## Postgres connection pool

asyncpg creates a pool with `min_size=10, max_size=10` by default. For most
pirn workloads you want to tune this:

```python
import asyncpg
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.postgres.postgres_store import PostgresStore

pool = await asyncpg.create_pool(
    dsn,
    min_size=5,
    max_size=20,        # tune to your concurrency level
    command_timeout=30, # seconds before a query is killed
)
store   = PostgresStore(pool=pool)
history = PostgresHistory(pool=pool)
```

### Sizing guidance

| scenario | min_size | max_size | notes |
|----------|----------|----------|-------|
| Single-process, low concurrency | 2 | 5 | CI, dev |
| Single-process, high concurrency | 5 | 20 | async workers, batch jobs |
| Multi-process (e.g. Celery workers) | 2 | 10 per process | multiply by worker count |
| Read-heavy analytics queries | 5 | 30 | lineage queries are cheap |

**Rule of thumb:** `max_size` should not exceed `(postgres max_connections / number of app processes) * 0.8`.
The default Postgres `max_connections` is 100; with 4 app processes that
gives `max_size = 20`.

### When to increase

- `asyncpg.TooManyConnectionsError` in logs → increase `max_size` or add
  PgBouncer in front.
- Pool acquire latency > 5 ms under load → increase `min_size` so warm
  connections are always available.

### When to decrease

- Postgres reports `too many connections` even at idle → decrease `min_size`.
- Memory pressure on the DB host → each connection uses ~5 MB; lower
  `max_size` across all clients.

## ValKey / Glide client

`valkey-glide` uses a single multiplexed connection by default. There is no
pool to configure for `ValKeyDataStore`; the client handles concurrent
requests via pipelining. For `ValKeyStore` the only configuration is the
`GlideClientConfiguration`:

```python
from glide import GlideClient, GlideClientConfiguration, NodeAddress

config = GlideClientConfiguration(
    [NodeAddress(host="localhost", port=6379)],
    request_timeout=250,   # ms; default is 250
    reconnect_strategy=...,
)
client = await GlideClient.create(config)
```

For cluster deployments use `GlideClusterClient` instead.

## SQLite

SQLite's single-writer model means all `record_run` calls are serialised.
For single-process deployments this is fine — the batched `executemany`
introduced in Phase 3 sustains ~5 000 lineage writes/sec in WAL mode.

To enable WAL mode (recommended for concurrent readers):

```python
import sqlite3
conn = sqlite3.connect("pirn.db")
conn.execute("PRAGMA journal_mode=WAL")
conn.execute("PRAGMA synchronous=NORMAL")  # faster, still safe
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
history = SQLiteHistory(connection=conn)
```

For multi-process deployments, switch to `PostgresHistory`.

## S3 / MinIO

`S3DataStore` uses `aiobotocore` which manages its own connection pool via
`aiohttp`. The default pool size is 10 connections per session. To increase:

```python
import aiobotocore.session
from pirn.backends.s3_data_store import S3DataStore

store = S3DataStore(
    bucket="my-bucket",
    region="us-east-1",
    # pass a pre-configured session to control pool size
)
```

For high-throughput scenarios (>100 concurrent puts) consider sharding across
multiple buckets or using a multipart upload threshold.

## DataStore: large intermediate values

By default every successful knot output is written to the `DataStore`, so that
`ReplaySession` can replay a run without executing anything. Storage therefore
grows with the total size of a pipeline's intermediates, on every run. With
array- or frame-heavy pipelines that dominates everything else in this page.
PIR-885 adds two controls.

- **Per knot.** `KnotConfig(value_retention=ValueRetentionMode.RECOMPUTE)` (YAML:
  `value_retention: recompute`) keeps the knot's output out of the store. Lineage
  still records its hash. A replay re-executes the knot on its replayed inputs and
  serves the result only if it hashes to the recorded value.
- **Per store.** `max_value_bytes=N` on any built-in store (`InMemoryDataStore`,
  `LocalDiskDataStore`, `S3DataStore`, `GCSDataStore`, `AzureBlobDataStore`,
  `ValKeyDataStore`) declines any value whose serialized size exceeds `N`. Such
  values take the same recompute-and-verify path on replay.

```python
from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.signer import Signer
from pirn.core.knot_config import KnotConfig
from pirn.core.value_retention_mode import ValueRetentionMode

store = LocalDiskDataStore("/var/lib/pirn/values", signer=Signer.from_env(),
                           max_value_bytes=64 * 1024 * 1024)   # 64 MiB per value
decoded = DecodeSurvey(raw=raw, _config=KnotConfig(   # DecodeSurvey: your knot
    id="decode", value_retention=ValueRetentionMode.RECOMPUTE))
```

Measured on the CI image (8 CPUs, shared with other jobs), signed
`LocalDiskDataStore`, ten knots each producing a 50 MiB float64 array from a seed,
one terminal reducing them (`packages/pirn-core/tests/perf/test_bench_value_retention.py`):

| policy | stored | run | replay |
|--------|-------:|----:|-------:|
| `STORE` (default) | 500 MiB | 3.1 s | 6.0–6.5 s |
| `RECOMPUTE` on the ten array knots | < 1 KiB | 1.0 s | 1.2–1.4 s |
| `STORE` + `max_value_bytes=8 MiB` | < 1 KiB | 1.5–1.6 s | 2.1 s |

Read the numbers as relative. The arrays here are cheap to rebuild, which is
exactly the case `RECOMPUTE` is for. For a knot that takes minutes to compute a
small value, storing it is still right. A threshold run costs more than
`RECOMPUTE`: the store encodes each value to measure it before declining it.
A `STORE` replay costs more than its run because it reads every value back,
verifies its signature, and writes it again under the replayed run.

### Choosing

- Use `RECOMPUTE` for **deterministic** knots whose output is large relative to the
  cost of rebuilding it from their inputs: decoding, reshaping, joins, feature
  matrices. A chain of such knots is fine; replay rebuilds it in order.
- Do not use it for knots that call the network, read a clock or a random source,
  or have side effects. pirn cannot tell these apart, so nothing stops you
  setting `RECOMPUTE` on one. Its run records normally, and its replay fails with
  `ReplayMismatchError` naming the knot as nondeterministic.
- Set `max_value_bytes` as a safety net on stores with a hard per-object budget
  (ValKey memory, an object-store quota). It applies to every knot, so the same
  determinism caveat applies to anything large enough to trip it.
- Neither setting changes `knot_config_hash`, so existing recordings stay
  replayable when you change them.

### Value formats

Serializing stores write numpy arrays as `.npy` and `pyarrow` tables, `polars`
frames and `pandas` frames as Arrow IPC instead of pickle. Each is the same
size as the pickled array or smaller, and reading one never runs `pickle.loads`.
A pandas frame Arrow cannot reproduce exactly (non-string column labels, `object`
columns, a `DatetimeIndex` with a `freq`) is pickled as before. Size `ValKey`
memory and object-store quotas on the serialized size; for numeric arrays that
is the array's `nbytes` plus a header of about 100 bytes, and a further 32 bytes
when signing.
