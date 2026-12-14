# Backends

pirn splits persistence into three independent roles. Pick the right implementation for each role and combine them freely.

| Role | Interface | Question it answers |
|------|-----------|---------------------|
| `TapestryStore` | `pirn.backends.base.tapestry_store.TapestryStore` | Where does the tapestry *definition* live? |
| `RunHistory` | `pirn.backends.base.run_history.RunHistory` | Where are lineage records and run summaries persisted? |
| `DataStore` | `pirn.backends.base.data_store.DataStore` | Where do intermediate values live between knots? |

---

## Capability matrix

| Backend | TapestryStore | RunHistory | DataStore | Subscribable | Notes |
|---------|:---:|:---:|:---:|:---:|-------|
| `InMemoryStore / InMemoryHistory / InMemoryDataStore` | Y | Y | Y | Y | Default. Single-process; lost on exit. Thread-safe via locks. History and values are bounded — see `retention` below. |
| `SQLiteStore / SQLiteHistory` | Y | Y | — | N | Single-host durable. WAL mode recommended. |
| `PostgresStore / PostgresHistory` | Y | Y | — | Y | OLTP. Async via `asyncpg`. Connection pooling required. Subscribable via LISTEN/NOTIFY. |
| `DuckDBHistory` | — | Y | — | N | OLAP queries on lineage. Best as a read-path target. |
| `LocalDiskDataStore` | — | — | Y | N | Content-addressed files per value; survives restarts. |
| `S3DataStore` | — | — | Y | N | Distributed object storage. Requires `pirn-core[s3]`. |
| `GCSDataStore` | — | — | Y | N | Google Cloud Storage. Requires `pirn-core[gcs]`. |
| `AzureBlobDataStore` | — | — | Y | N | Azure Blob Storage. Requires `pirn-core[azure]`. |
| `ValKeyStore / ValKeyDataStore` | Y | — | Y | Y | Low-latency. Optional TTL on data values. Requires `pirn-core[valkey]`. Subscribable via pub/sub. |

A `—` means *no such class exists*, not "undocumented". In particular there is
**no `SQLiteDataStore` and no `PostgresDataStore`**: `SQLiteStore` and
`PostgresStore` implement `TapestryStore`, which is a different interface from
`DataStore`, so choosing SQLite or Postgres for the tapestry definition does not
also give you a data store. The six classes above are the complete shipped
`DataStore` roster. Pair a SQLite or Postgres deployment with
`LocalDiskDataStore`, one of the object-store backends, or `ValKeyDataStore` —
that is what the deployment recipes below do.

---

## TapestryStore

### InMemoryStore (default)

```python
from pirn.tapestry import Tapestry
t = Tapestry()  # InMemoryStore is the default
```

No configuration. All knots are lost when the process exits. Suitable for tests, notebooks, and pipelines where the tapestry is reconstructed from code on each start.

### SQLiteStore

```python
from pirn.backends.sqlite.sqlite_store import SQLiteStore

t = Tapestry(store=SQLiteStore("pirn.db"))
```

No extra required (stdlib `sqlite3`). Uses WAL journal mode by default. Single-writer model — concurrent writers must serialize through SQLite's locking. Fine for single-process deployments.

### PostgresStore

```python
from pirn.backends.postgres.postgres_store import PostgresStore

store = PostgresStore(dsn="postgresql://user:pass@host/db")
t = Tapestry(store=store)
```

Requires `pip install "pirn-core[postgres]"`. Connection pooled via `asyncpg`. Schema is versioned with migrations applied automatically on first connection.

### ValKeyStore

```python
from pirn.backends.valkey.valkey_store import ValKeyStore

store = ValKeyStore(url="redis://localhost:6379", ttl=3600)
t = Tapestry(store=store)
```

Requires `pip install "pirn-core[valkey]"`. Uses `valkey-glide`. Optional TTL for ephemeral tapestries — useful in serverless deployments.

---

## RunHistory

### InMemoryHistory (default)

Lost on process exit. Suitable for tests and one-shot runs where you read the `RunResult` immediately.

### SQLiteHistory

```python
from pirn.backends.sqlite.sqlite_history import SQLiteHistory

t = Tapestry(history=SQLiteHistory("pirn.db"))
```

Can share the same database file as `SQLiteStore`. Sustains ~5,000 lineage writes/sec in WAL mode. Switch to `PostgresHistory` for multi-process deployments.

### DuckDBHistory

```python
from pirn.backends.duckdb_history import DuckDBHistory

history = DuckDBHistory("lineage.duckdb")
```

Requires `pip install "pirn-core[duckdb]"`. Column-oriented — scanning millions of lineage rows for `P99(duration_ms) GROUP BY knot_id` is orders of magnitude faster than SQLite for the same query. Best used as a read path (write to Postgres, sync to DuckDB for analytics).

### PostgresHistory

```python
from pirn.backends.postgres.postgres_history import PostgresHistory

history = PostgresHistory(dsn="postgresql://...")
t = Tapestry(history=history)
```

Requires `pip install "pirn-core[postgres]"`. Multi-host writes, transactional, replication-friendly. Schema-versioned.

---

## DataStore

### InMemoryDataStore (default)

Lost on process exit. Suitable for short-lived pipelines and tests.

Being ephemeral, it keeps a **bounded** working set: past `max_values` (default 10,000) the least recently used value is evicted. Reads refresh a value's recency, so a long-running loop's invariant inputs stay resident while genuinely idle values are dropped.

```python
from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore

t = Tapestry(data_store=InMemoryDataStore(max_values=500))
```

Every backend declares what it keeps through `DataStore.retention`, so a consumer asks the store rather than inferring from its class:

```python
t.data_store.retention.is_bounded   # True for InMemoryDataStore
t.data_store.retention.max_values   # 10_000 by default; None means durable
t.data_store.retention.max_value_bytes  # None unless a per-value size limit is set
```

Every built-in store also takes `max_value_bytes=N`. A value whose serialized size exceeds `N` is not written: `put` returns `False`, the lineage row is marked `value_stored=False`, and a replay recomputes the value and verifies it by hash. A knot can opt out of storage on its own with `KnotConfig(value_retention=ValueRetentionMode.RECOMPUTE)`. See [Deployment sizing](../deployment-sizing.md#datastore-large-intermediate-values) for when to use each (PIR-885).

An evicted value is gone the same way a scrubbed one is: `has()` returns `False` and `get()` raises. It raises `ValueEvictedError` (a `KeyError` subclass) rather than a bare `KeyError`, so "this store let it go" is distinguishable from "this was never here". A read never returns `None` in place of a value.

This matters most for `LoopSubTapestry`, which is unbounded by design — a conversational loop produces a fresh set of values every turn, and since PIR-837 those land in the outer tapestry's store. Use a durable `DataStore` when those values must outlive the working set.

### LocalDiskDataStore

```python
from pirn.backends.local_disk_data_store import LocalDiskDataStore

data = LocalDiskDataStore("/var/pirn/data")
t = Tapestry(data_store=data)
```

One file per value, named by content hash. Survives process restarts. Supports `scrub()` for GDPR-style value erasure (the lineage hash reference remains intact).

!!! warning "Pickle serialisation"
    `LocalDiskDataStore` uses pickle. Only use it when the backing directory is not writable by adversaries.

### S3DataStore

```python
from pirn.backends.s3_data_store import S3DataStore

data = S3DataStore(bucket="pirn-data", prefix="runs/", region="us-east-1")
t = Tapestry(data_store=data)
```

Requires `pip install "pirn-core[s3]"`. Uses `aioboto3`. Suitable for large intermediate values and multi-worker deployments. Supports multipart upload.

!!! warning "Pickle serialisation"
    `S3DataStore` uses pickle. Only use it when the S3 bucket is not writable by adversaries or untrusted pipelines.

### ValKeyDataStore

```python
from pirn.backends.valkey.valkey_data_store import ValKeyDataStore

data = ValKeyDataStore(url="redis://localhost:6379", ttl_seconds=3600)
t = Tapestry(data_store=data)
```

Requires `pip install "pirn-core[valkey]"`. Sub-millisecond get/put. TTL causes values to auto-expire — useful for streaming pipelines where data has a natural expiry.

!!! warning "Pickle serialisation"
    `ValKeyDataStore` uses pickle. Only use it when the ValKey instance is not writable by adversaries.

---

## Decision guide

### Local development

No infrastructure, no persistence needed between runs:

```python
t = Tapestry()  # all defaults
```

### Single-host durable

One machine, survives restarts, no external services:

```python
from pirn.tapestry import Tapestry
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.backends.sqlite.sqlite_store import SQLiteStore
from pirn.backends.local_disk_data_store import LocalDiskDataStore

t = Tapestry(
    store=SQLiteStore("pirn.db"),
    history=SQLiteHistory("pirn.db"),
    data_store=LocalDiskDataStore("./pirn-data"),
)
```

Good for: cron pipelines, ETL jobs, solo developers, CI runners. Avoid for write-heavy multi-process workloads — SQLite serialises writers.

### Single-host with analytics

Add DuckDB for fast lineage queries:

```python
from pirn.backends.sqlite.sqlite_store import SQLiteStore
from pirn.backends.duckdb_history import DuckDBHistory
from pirn.backends.local_disk_data_store import LocalDiskDataStore

t = Tapestry(
    store=SQLiteStore("pirn.db"),
    history=DuckDBHistory("lineage.duckdb"),
    data_store=LocalDiskDataStore("./pirn-data"),
)
```

### Distributed — high-throughput

Multiple hosts, durable lineage, large values:

```python
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.postgres.postgres_store import PostgresStore
from pirn.backends.s3_data_store import S3DataStore

t = Tapestry(
    store=PostgresStore(dsn="postgresql://..."),
    history=PostgresHistory(dsn="postgresql://..."),
    data_store=S3DataStore(bucket="pirn-data", prefix="runs/"),
)
```

### Serverless / short TTL

ValKey for ephemeral values, Postgres for durable lineage:

```python
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.valkey.valkey_data_store import ValKeyDataStore
from pirn.backends.valkey.valkey_store import ValKeyStore

t = Tapestry(
    store=ValKeyStore(url="redis://...", ttl=300),
    history=PostgresHistory(dsn="postgresql://..."),
    data_store=ValKeyDataStore(url="redis://...", ttl_seconds=3600),
)
```

### Quick reference

| Deployment | Store | History | DataStore |
|------------|-------|---------|-----------|
| Local dev | `InMemory` | `InMemory` | `InMemory` |
| Single-host durable | `SQLite` | `SQLite` | `LocalDisk` |
| Single-host analytics | `SQLite` | `DuckDB` | `LocalDisk` |
| Multi-host | `Postgres` | `Postgres` | `S3` |
| Multi-host + OLAP | `Postgres` | `Postgres` + DuckDB reader | `S3` |
| Serverless / short TTL | `ValKey` | `Postgres` | `ValKey` |

---

## Subscribable stores

For mid-run extension (knots registered while a run is in progress), the store must implement `SubscribableStore`. `InMemoryStore`, `PostgresStore`, and `ValKeyStore` all implement this interface. Pass `extensible=True` to `tapestry.run()`:

```python
result = await tapestry.run(request, extensible=True)
```

**See also:** [Deployment Sizing](deployment.md), [API — Backends](../api/backends.md)
