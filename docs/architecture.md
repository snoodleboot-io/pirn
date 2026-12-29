# pirn Architecture

**Version:** 0.3.0 (Phase 3)  
**Last Updated:** 2026-04-29  
**Audience:** engineers extending, deploying, or debugging the pirn framework

---

## Table of Contents

1. [System Overview](#1-system-overview)
2. [Core Concepts](#2-core-concepts)
3. [Architecture Layers](#3-architecture-layers)
4. [Execution Model](#4-execution-model)
5. [Storage Backend Matrix](#5-storage-backend-matrix)
6. [Distributed Execution](#6-distributed-execution)
7. [Streaming vs Trigger Architecture](#7-streaming-vs-trigger-architecture)
8. [YAML Pipeline Loader](#8-yaml-pipeline-loader)
9. [Extension Points](#9-extension-points)
10. [Mermaid Diagrams](#10-mermaid-diagrams)

---

## 1. System Overview

### What pirn Is

pirn is an async Python pipeline framework for defining, executing, and observing directed acyclic graphs (DAGs) of typed, async units of work. Pipelines are composed of **knots** — strongly-typed async functions with explicit dependency wiring — that the framework executes in topological order with concurrency between independent nodes.

**Problems pirn solves:**

- **Dependency tracking without ceremony.** Wiring a knot's output to another knot's input is a constructor argument. The framework derives execution order automatically.
- **Content-addressed lineage.** Every value that flows through a run is hashed and recorded in a lineage ledger. Two runs that produce identical values share the same hash, enabling cross-run comparisons without extra infrastructure.
- **Failure isolation.** Three error policies (SKIP_IF_PARENT_FAILED, RECEIVE_ERRORS, REQUIRE_ALL_PARENTS) control how failure propagates through the graph without manually writing try/except chains.
- **Swappable backends.** Storage (TapestryStore, RunHistory, DataStore), dispatch (LocalDispatcher, ThreadDispatcher, CeleryDispatcher, DaskDispatcher, RayDispatcher), and observability (Emitter) are all base classes you subclass. Production deployments swap to Postgres/S3/Kafka without touching pipeline code.
- **Run replay and diffing.** `KnotDiff.replay_run` / `KnotDiff.compare_runs` in `pirn/knot_diff.py` let operators re-execute a past run with altered parameters and diff the results knot-by-knot by output hash.

### Version / Phase Status

| Phase | Status | Key additions |
|-------|--------|---------------|
| 1 | Complete | Knot/Tapestry/Engine core, InMemory backends, LocalDispatcher |
| 2 | Complete | Skipped result, ErrorPolicy, Optional, ThreadDispatcher, StreamingSource, Trigger, Branch, Gate, Map, Reduce, Aggregator, YAML loader |
| 3 | Complete | Postgres/SQLite/DuckDB/ValKey/S3/Disk backends, CeleryDispatcher, DaskDispatcher, RayDispatcher, OpenTelemetry/Kafka/Valkey/Webhook emitters, Cron/HTTP/Kafka/Valkey triggers, mid-run extension, replay/diff utilities, tapestry-check CLI |

### High-Level Component Map

```
User Code
    │
    ├── @KnotFactory.knot decorator / Knot subclasses   ← pirn/core/knot.py
    ├── KnotConfig / ErrorPolicy            ← pirn/core/knot_config.py + pirn/core/error_policy.py
    ├── Tapestry context manager            ← pirn/tapestry.py
    │       │
    │       └── tapestry.run(RunRequest)
    │               │
    │               ▼
    │           Engine                      ← pirn/engine/engine.py
    │               │
    │       ┌───────┼──────────────────┐
    │       ▼       ▼                  ▼
    │     Shed   Dispatcher        RunContext
    │  (graph)  (local/thread/     (lineage,
    │           celery/dask/ray)    status,
    │                               exceptions)
    │
    ├── Storage layer
    │       ├── TapestryStore  (InMemory / SQLite / Postgres / ValKey)
    │       ├── RunHistory     (InMemory / SQLite / DuckDB / Postgres)
    │       └── DataStore      (InMemory / Disk / S3 / ValKey)
    │
    ├── Observability layer
    │       └── Emitters       (Log / Kafka / OpenTelemetry / Valkey / Webhook)
    │
    ├── Trigger layer
    │       └── Triggers       (Cron / HTTP / Kafka / Valkey)
    │
    ├── Streaming layer
    │       └── StreamingSources (Iterable / FileTail / Kafka)
    │
    └── Tooling
            ├── YAML Loader    ← pirn/yaml_loader/
            ├── tapestry-check ← pirn/check/
            └── replay / diff  ← pirn/knot_diff.py, pirn/recording/
```

---

## 2. Core Concepts

### 2.1 Knot Lifecycle

**Construction → Validation → Registration → Execution**

**Construction** (`pirn/core/knot.py:Knot.__init__`)

A knot is constructed with keyword arguments matched against the signature of its `process()` method. The framework partitions kwargs at construction time:

- Arguments whose value is a `Knot` instance become **parents** — stored in `self._mutable_parents`.
- All other arguments become **config values** — stored in `self._mutable_config_values`.
- The reserved `_config=KnotConfig(id=...)` kwarg is required. The `id` field is mandatory; no auto-generation occurs.
- The reserved `tapestry=` kwarg selects explicit tapestry registration.

Two important type errors are caught eagerly:
- Unknown kwargs (not in `process()` signature) → `TypeError` immediately.
- Missing required inputs (declared in `process()` but not supplied) → `TypeError` immediately.

This means misconfigured pipelines fail at definition time, not at run time.

If `validate_io=True` (the default), Pydantic `TypeAdapter`s are built once per class at construction and applied at dispatch time.

**Validation** (`Knot._build_adapters`)

After the constructor runs, `TypeAdapter`s are built from `get_type_hints(type(self).process)`. These adapters are used in `__call__` to validate both inputs and the return value against the declared types.

**Registration** (`Tapestry.register`)

Registration happens at the end of `Knot.__init__`:

```python
target_tapestry = tapestry or RunContextVars.tapestry.get(None)
if target_tapestry is not None:
    target_tapestry.register(self)
```

`RunContextVars.tapestry` (`pirn/core/run_context_vars.py`) is a `contextvars.ContextVar` — async-safe, task-local. Inside a `with Tapestry() as t:` block the var is set; knots register themselves without any explicit call.

The tapestry delegates to its `TapestryStore.register(knot)`. `InMemoryStore` checks identity: the same instance registered twice is a no-op; two different instances with the same id raise `DuplicateKnotError`.

**Execution** (`Knot.__call__`)

The engine calls `await knot(parent_results)`. The flow inside `__call__`:

1. Merge `_mutable_config_values` with `parent_results` (parent values override config for the same name).
2. If `validate_io`, call `_validate_inputs(kwargs)` via TypeAdapters → returns `Err` on failure.
3. `await self.process(**kwargs)` — user code.
4. If `validate_io`, validate the return value → returns `Err` on failure.
5. Return `Ok(value=result)`.

Any exception from `process()` is caught with `except BaseException` and becomes `Err(record=ExceptionRecord.for_knot(knot_id, exc))` — a placeholder with `run_id="<unbound>"` (a cancellation of the task running the knot is the one exception and propagates). The engine re-registers these placeholder records with the live `ExceptionManager`.

After `_frozen = True` is set (last line of `__init__`), `__setattr__` rejects any attribute writes that do not start with `_mutable_`:

```python
def __setattr__(self, name: str, value: Any) -> None:
    if self._frozen and not name.startswith("_mutable_"):
        raise AttributeError(...)
```

This enforces the immutability-after-construction contract. The `_mutable_` prefix is the escape hatch used by the framework itself (e.g., `Parameter.bind_value`).

### 2.2 Result Type

**File:** `pirn/core/result.py`

```
Result[T] = Ok[T] | Err | Skipped
```

All three are frozen Pydantic models. The engine produces one per knot per run.

| Variant | Fields | Semantics |
|---------|--------|-----------|
| `Ok[T]` | `value: T` | Knot ran and returned successfully. |
| `Err` | `record: ExceptionRecord` | Knot raised an exception or a synthetic failure was injected by the engine. |
| `Skipped` | `reason: str`, `detail: dict` | Knot was deliberately not run: Optional opt-out, Branch non-selected path, Gate closed, or error policy propagation. |

**Propagation rules:**

- `Ok` propagates the raw `value` to children (unless the child uses `RECEIVE_ERRORS`).
- `Err` causes children with `SKIP_IF_PARENT_FAILED` to become `Skipped`, children with `REQUIRE_ALL_PARENTS` to produce a synthetic `Err`, and children with `RECEIVE_ERRORS` to receive the `Err` object directly.
- `Skipped` is treated identically to `Err` by `SKIP_IF_PARENT_FAILED` and `REQUIRE_ALL_PARENTS`. `RECEIVE_ERRORS` children also receive the `Skipped` object directly.

`unwrap()` exists on all three for convenience; it raises on non-`Ok`.

### 2.3 ErrorPolicy

**File:** `pirn/core/error_policy.py:ErrorPolicy` (StrEnum)

Applied per knot in `Engine._decide()` (`pirn/engine/engine.py`):

```
SKIP_IF_PARENT_FAILED   (default)
RECEIVE_ERRORS
REQUIRE_ALL_PARENTS
```

**`SKIP_IF_PARENT_FAILED`** (default)

If any parent produced `Err` or `Skipped`, this knot returns `Skipped(reason="parent_failed_or_skipped", detail={...})` without calling `process()`. The Skipped propagates downstream. The one exception to the generic reason: when every skipped parent carries a propagating skip of one shared reason (a `Gate` closed by a `Check` that sets `skip_reason`, e.g. `"approval_denied"`), the knot records that reason instead. This is the right choice for most knots that cannot meaningfully proceed without upstream data.

Example: a chain `A → B → C` where B fails. Both C (child of B) and any knot downstream of C are Skipped, not Err.

**`RECEIVE_ERRORS`**

The engine calls `process()` unconditionally, passing `Result` objects directly as arguments instead of unwrapped values. The knot author handles `Err` and `Skipped` cases explicitly. Use for aggregation, fallback, or circuit-breaker knots.

Example:

```python
async def process(self, left: Result[int], right: Result[int]) -> int:
    lv = left.unwrap() if left.is_ok else 0
    rv = right.unwrap() if right.is_ok else 0
    return lv + rv
```

**`REQUIRE_ALL_PARENTS`**

If any parent produced `Err` or `Skipped`, the engine injects a synthetic `Err` (without calling `process()`) by creating an `ExceptionRecord` via `ctx.exceptions.record(knot_id, RuntimeError(...))`. Use when partial inputs are meaningless and a clear failure signal is preferable to silent skips.

### 2.4 Optional

**File:** `pirn/core/optional.py:Optional`

`Optional` is a class decorator, not a mixin or a knot subclass. `Optional(KnotClass, _config=..., **kwargs)` constructs `KnotClass` with its failures made non-fatal:

```python
class FetchPrefs(Knot):
    async def process(self, user_id: str) -> dict: ...

prefs = Optional(FetchPrefs, user_id=user, _config=KnotConfig(id="prefs"))
```

- On successful construction it returns an instance of a dynamic subclass of `FetchPrefs` (same class name, one graph node) whose `__call__` converts an `Err` — or a `Skipped` the knot returned — into `Ok(Skipped(reason="optional", detail={...}))`. The engine records the knot as succeeded; `detail` carries the phase, error type and message.
- If construction raises, it returns a same-named stub knot with the same id that emits that `Skipped`, with the construction error in `detail`.
- `isinstance(knot, Optional)` is true for both outcomes (`OptionalMeta.__instancecheck__` checks the `OptionalMarker` mixin).

The difference from `ErrorPolicy` is about *the knot's own outcome*, not how it handles parent failures: `error_policy=SKIP_IF_PARENT_FAILED` skips a knot whose *parents* failed, while `Optional` turns the knot's *own* failure into a value (`Skipped`) its consumers receive — an `Aggregator` can then pick the first non-skipped source.

### 2.5 Content-Addressed Lineage

**Files:** `pirn/core/content_hasher.py`, `pirn/core/knot_lineage.py`

Every value that flows through the pipeline is identified by a stable content hash. `ContentHasher.hash(value)` returns `sha256:<hex-digest>`.

**What gets hashed:**

- Knot output values (stored in `KnotLineage.output_hash` and as key in `DataStore`).
- Each parent's input value (stored per-name in `KnotLineage.parent_input_hashes`).
- The knot's config (`KnotLineage.knot_config_hash` via `knot.config.model_dump(mode="json")`).

**Why sha256:** collision resistance at acceptable cost. Hex-encoded because hashes appear in logs and JSON where hex is universally readable.

**Canonicalisation rules** (`ContentHasher._canonicalise`):

| Type | Canonical form |
|------|---------------|
| Pydantic model | `{"__model__": ClassName, "data": <dict>}` |
| Mapping | `{"__map__": [[k, v], ...]}` with keys sorted by `str(key)` |
| Sequence (list, tuple) | `{"__seq__": [...]}` — order preserved |
| Set/frozenset | `{"__set__": [sorted element hashes]}` — order-independent |
| Primitives | JSON-native |
| bytes | `{"__bytes__": hex_string}` |
| `__pirn_canonical__()` hook | the hook's return value, canonicalised |
| `Payload` | `{"__payload__": TypeName, "metadata": <frame>, "data": <content digest of data>}` |
| `Ok` | `{"__ok__": <hash of value>}` |
| int wider than 2000 bits | `{"__bigint__": hex_string}` |
| numpy array / scalar | `{"__ndarray__": {"dtype", "shape", "sha256"}}` — SHA-256 tree digest of the C-order bytes |
| pandas / polars / Arrow | column labels, dtypes and values (numeric columns through the numpy form) |
| Opaque | `sha256:unhashable:<TypeName>` sentinel |

Type tags (`__model__`, `__map__`, `__seq__`, `__set__`, `__bytes__`) prevent cross-type hash collisions.

**Hash identity vs audit view:** a `Payload`'s hash covers its data through `ContentHasher.content_digest`, which walks dataclasses and models field by field and digests a leaf with no canonical form from its pickle; its audit view (`_pirn_audit_dict`, what run history persists) stays the frame alone. The digest is computed once per payload instance, and the engine hashes each emitted value once (`RunValueHashes`): an output is always hashed fresh — a knot may mutate an input and return it — and its lineage row and every child's input hash reuse that hash. A value with no canonical form is never keyed by the shared `unhashable` sentinel; the engine falls back to `content_digest`, then to a token unique to the value.

**Pickle-digested leaves:** a leaf with no canonical form is identified by its pickle. A type whose `__getstate__` or `__reduce__` drops part of its state digests equal to another instance that differs only in that state; give such a type a `__pirn_canonical__()` hook naming everything that identifies it.

**Stability guarantees:** stable within a Python deployment (same major version, same pirn version). Cross-deployment stability is guaranteed for Pydantic models, dicts, lists, primitives, and bytes. Opaque types fall back to `repr`, which is not cross-process stable; these produce the `unhashable` sentinel rather than a false equality.

**DataStore / Lineage split:** `KnotLineage` holds hashes only; the actual values live in the `DataStore` keyed by the same hash. This means:

- Lineage can be retained indefinitely for auditing.
- Data can be scrubbed (TTL, privacy) without breaking the lineage graph.
- Two runs that produce the same output value share one DataStore entry.

A `RunResult` read back from a persistent `RunHistory` (SQLite, DuckDB, Postgres) carries `outputs` only as an audit view (`RunRecordJson`: opaque values as their `_pirn_audit_dict`, anything without a JSON form as a type/shape descriptor); only the default `InMemoryHistory` hands back the live object. Typed values that must survive any backend come from `DataStore.get(lineage.output_hash)`, which is what replay and session resume read.

---

## 3. Architecture Layers

### 3.1 User API Layer

**Files:** `pirn/core/knot.py`, `pirn/core/knot_config.py`, `pirn/core/error_policy.py`, `pirn/tapestry.py`

**Knot subclassing:**

```python
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.error_policy import ErrorPolicy

class EnrichUser(Knot):
    async def process(self, user_id: str, lookup_table: dict) -> dict:
        return lookup_table.get(user_id, {})
```

**`@KnotFactory.knot` decorator:**

```python
from pirn.core.knot_factory import KnotFactory

@KnotFactory.knot
async def double(x: int) -> int:
    return x * 2
```

`@KnotFactory.knot` creates a `KnotFactory` that returns a new `Knot` subclass on each call. The factory exposes `.fn` (the original function) and `.knot_class` (the generated subclass). Sync functions are wrapped via `asyncio.to_thread` automatically.

**KnotFactory:**

`KnotFactory.__call__(**kwargs)` delegates to `self.knot_class(**kwargs)`. This makes `@KnotFactory.knot`-decorated functions call-compatible with Knot subclasses — both can be passed to Map's `each=` or the YAML loader's `known_callables`.

**Tapestry context manager:**

```python
with Tapestry(store=..., history=..., data_store=..., dispatcher=..., emitters=[...]) as t:
    p = Parameter(name="user_id", type_=str, _config=KnotConfig(id="user_id"))
    enriched = EnrichUser(user_id=p, lookup_table={...}, _config=KnotConfig(id="enrich"))
    # enriched is now registered with `t`
```

`Tapestry.__enter__` sets `RunContextVars.tapestry` via `ContextVar.set`; `__exit__` resets via the saved token. The ContextVar is async-safe and task-local in asyncio.

**Connection to the next layer:**

`Tapestry.run(request)` builds an `Engine`, derives terminals, and calls `engine.execute(terminals, ...)`.

### 3.2 Pipeline Graph Layer

**Files:** `pirn/tapestry.py`, `pirn/engine/shed/`, `pirn/core/parameter.py`

**Knot wiring:**

A knot's parents are any constructor kwargs whose value is a `Knot` instance. These are stored in `knot._mutable_parents: dict[str, Knot]`. The key is the `process()` parameter name; the value is the parent knot.

**Parent/config partitioning:**

At construction, `Knot.__init__` iterates all kwargs and sorts them:

```python
for name, value in kwargs.items():
    if isinstance(value, Knot):
        parents[name] = value
    else:
        config_values[name] = value
```

**Terminals:**

`Tapestry.terminals()` computes terminal knots on demand (O(n)):

```python
referenced: set[str] = set()
for k in all_knots:
    for parent in k.parents.values():
        referenced.add(parent.knot_id)
return [k for k in all_knots if k.knot_id not in referenced]
```

A terminal is any knot not referenced as a parent by any other knot in the tapestry. These are the "sinks" — the engine executes up to these.

**Shed construction (`Shed.from_terminals`):**

The `Shed` (`pirn/engine/shed/`) is a per-run, ephemeral view of the subgraph reachable from the terminal set. It is built via BFS from terminals, walking `knot.parents` references:

- `knots: dict[str, Knot]` — all reachable knots by id.
- `edges_by_child: dict[str, list[Edge]]` — for each knot, the list of parent edges.
- `children_by_parent: dict[str, list[str]]` — inverse: for each parent id, the list of child ids.

`Edge` is a frozen Pydantic model: `(child_id, parent_id, name)`.

After BFS, a DFS cycle check runs (`CycleDetector.detect`, `pirn/engine/shed/cycle_detector.py`). If a cycle is found, `ShedError` is raised.

The shed also computes `topological_order()` via Kahn's algorithm with sorted-within-layer determinism.

The Shed is not part of the public API. It is an engine internal.

### 3.3 Execution Layer

**Files:** `pirn/engine/engine.py`, `pirn/engine/shed/`, `pirn/engine/dispatchers/dispatcher.py`

**Engine:**

`Engine` (`pirn/engine/engine.py:Engine`) owns no state across runs. It is constructed with a `Dispatcher` and its `execute(terminals, request, history, data_store, emitters, extensible_store)` method runs one complete pipeline execution.

**Admission loop:**

```
tracker = DependencyTracker(shed)          # unresolved-parent counts, levels
ready   = ReadyQueue(tracker.initially_ready())
gate    = UnboundedAdmission()         # the default admits everything

loop:
    merge any mid-run-registered knots     # newcomers may be ready at once

    while ready.pop_admissible(gate) -> knot:
        decision = _decide(knot, results)  # error policy
        if decision is Skipped/Err:
            record directly; release children into `ready`
        else:
            materialize inputs; create asyncio.Task(dispatch)

    if nothing is running: stop
    wait for the next completion (done-callback queue), then for each completed task:
        rebind Err records to live ExceptionManager
        persist Ok value to DataStore / transport
        record lineage (finished_at stamped when the knot finished)
        tracker.resolve(knot) -> children whose parents are all resolved -> `ready`

sort lineage, exceptions, skipped and outputs by (level, dispatched, topo index)
```

A knot is scheduled the moment its own parents have resolved, not when a whole "wave" of unrelated knots has finished: completions are processed one at a time as they happen, so a fast knot's children start while its slow siblings are still running (PIR-841). Each dispatched task reports itself on a completion queue through a done-callback, so the engine wakes once per completion at O(1) cost, and it finds newly ready knots by decrementing their unresolved-parent counts, so a chain of *n* knots costs O(n) scheduling work rather than a rescan of the topological order per step. A knot is decided, materialized and turned into a task only once the run's `Admission` admits it; the default `UnboundedAdmission` admits every ready knot immediately.

Per-knot records do not depend on completion order. `RunResult.lineage`, `exceptions`, `skipped` and `outputs` are sorted by `(level, dispatched, topological index)`, where `level` is the knot's depth from the roots; for a graph without mid-run registrations that is exactly the order the earlier wave loop produced. `status_events` and live `on_status` delivery are the exception: they follow real state transitions, so sibling knots' events interleave in the order the knots actually start and finish.

**`_decide()`:**

Returns one of:
- `dict[str, Any]` — resolved inputs (raw values for SKIP_IF_PARENT_FAILED and REQUIRE_ALL_PARENTS; `Result` objects for RECEIVE_ERRORS).
- `Skipped` — knot will be skipped.
- `Err` — synthetic failure (REQUIRE_ALL_PARENTS policy).

**Dispatcher base class** (`pirn/engine/dispatchers/dispatcher.py`):

```python
class Dispatcher:
    @property
    def name(self) -> str:
        raise NotImplementedError

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        raise NotImplementedError
```

`LocalDispatcher` calls `await knot(inputs)` directly in the event loop.  
`ThreadDispatcher` submits to a `ThreadPoolExecutor` via `loop.run_in_executor`, spinning a new event loop in each worker thread via `asyncio.run(knot(inputs))`.

**Mid-run extension (`extensible=True`):**

When `extensible_store` is passed to `engine.execute`, the engine subscribes to the store's `subscribe(callback)` method. New knots registered with the store during the run are queued in `pending_new`. Each time a knot completes, the engine calls `_merge_new_knots()` which:

1. Validates that every new knot's parent is already resolved (its result is reused, never re-run), still in the shed, or newly registered alongside it.
2. Inserts new knots into the shed's dicts directly (bypassing `Shed.from_terminals`).
3. Re-runs `_bind_parameters` for any new Parameter knots.
4. Starts tracking the new knots; any whose parents have all resolved join the ready queue at once.

A merged knot's `level` is at least one past the knot that registered it (read from the registering task's context), so its place in the reported order does not depend on which knot happened to finish first. A knot registered with no known registrar (a plain thread, an external orchestrator, or a Postgres/ValKey delivery) is reported in a final bucket after every knot with a known level, ordered by registration sequence and then knot id. See `docs/architecture/execution-model.md`.

Requires the store to implement `SubscribableStore` (`pirn/backends/base/subscribable_store.py`). `InMemoryStore`, `PostgresStore`, and `ValKeyStore` all implement this protocol (see `docs/subscribable-stores.md`).

### 3.4 Storage Layer

**Files:** `pirn/backends/__init__.py`, `pirn/backends/in_memory/`, plus sqlite, postgres, duckdb, valkey, s3, disk backends.

Three protocols (all `@runtime_checkable`):

**`TapestryStore`** — knot registry
- `register(knot)` — idempotent by identity, raises on id collision.
- `get(knot_id)` — retrieve knot by id.
- `all()` — list all knots.
- `snapshot()` → `TapestrySnapshot` — immutable view of knot ids at a moment in time.

**`RunHistory`** — run result and lineage persistence
- `record_run(result)` — persist a `RunResult`.
- `get_run(run_id)` — retrieve by id.
- `query_lineage_by_output_hash(hash)` — all lineage records with this output.
- `query_lineage_by_input_hash(hash)` — all lineage records that consumed this hash.
- `query_lineage_by_knot_id(knot_id)` — all runs of a specific knot.

**`DataStore`** — content-addressed value store
- `put(content_hash, value) -> bool` — store a value; returns `False` when the store declines it as larger than its `max_value_bytes`.
- `get(content_hash)` — retrieve; raises `KeyError` if absent.
- `has(content_hash)` — check existence.
- `scrub(content_hash)` — remove value; lineage referencing it remains intact.
- `retention` — a `ValueRetention` declaring the backend's count ceiling (`max_values`, PIR-839) and per-value size limit (`max_value_bytes`, PIR-885).

**Value retention (PIR-885).** By default the engine puts every successful knot output into the `DataStore`. That is what lets `ReplaySession` serve a recorded run without executing anything. It also means a pipeline with large intermediates stores every one of them on every run. Two controls change that:

- **Per knot:** `KnotConfig(value_retention=ValueRetentionMode.RECOMPUTE)` skips the write. `STORE` is the default.
- **Per store:** every built-in backend accepts `max_value_bytes=N`. A value whose serialized form is larger is declined: `put` returns `False`. The size is the encoded length before signing. Durable stores serialize anyway, so the check costs nothing extra. `InMemoryDataStore` encodes once to measure, and only when a limit is set.

Either way, the lineage row still records `output_hash`. It also records `value_stored=False`, the "value not stored" marker, and `extra["value_not_stored"]` says why (`"recompute"` or `"store_declined"`). Every `RunHistory` backend persists the marker: in-memory, the SQLite and DuckDB `lineage.value_stored` column (SQLite schema version 5), and the Postgres one (schema version 5).

On replay, `ReplaySession.resolve` first tries the store, because content addressing means an equal value may be there from another run. If the value is absent and the row is marked not stored, the engine re-executes the knot on its replayed inputs. `verify_recomputed` then compares the new output's hash with the recorded `output_hash`. A match is served. A mismatch raises `ReplayMismatchError`, naming the knot as nondeterministic. Topological dispatch makes a chain of recompute-only knots work: each link is rebuilt and verified before its children see it. A value that *was* stored and has since gone still raises `ReplayValueUnavailableError`; a knot that was never declared safe to re-run is never re-run.

Recomputing is only sound for a deterministic knot: same inputs, same output, and no side effect that must not repeat. pirn has no determinism or side-effect declaration on knots, so `RECOMPUTE` is not refused at construction; the always-on hash check is the guard. A nondeterministic knot set to `RECOMPUTE` (or whose value the store declined) records normally and fails loudly on replay, never silently serving a different value. Two more rules close the remaining gaps. A value whose hash is only an identity token (no canonical form) is stored even under `RECOMPUTE`, because a recompute of it could never be verified. And `value_retention` is excluded from `knot_config_hash`: where a value is kept is not part of what the knot computes, so changing the setting does not invalidate existing recordings.

**Native value formats (PIR-885).** The serializing stores (`LocalDiskDataStore`, `S3DataStore`, `GCSDataStore`, `AzureBlobDataStore`, `ValKeyDataStore`) encode values through `ValueCodec`, which uses `SerializerRegistry.native()`:

| Value | Format |
|-------|--------|
| `numpy.ndarray` (non-object dtype, not a subclass) | `.npy` |
| `pyarrow.Table` | Arrow IPC stream |
| `polars.DataFrame` | Arrow IPC (polars writer) |
| `pandas.DataFrame` (string column labels, no `object` columns) | Arrow IPC with pandas metadata, verified exact on write |
| anything else, or a value a native serializer refuses | cloudpickle |

A native value must round-trip exactly: dtype, shape and memory order; index type, names and `freq`; column labels and dtypes. The pandas serializer reads its own output back and compares it with `pandas.testing.assert_frame_equal(check_exact=True)` plus `attrs`. Anything Arrow would change (a `DatetimeIndex` `freq`, say) falls back to pickle. A native payload is `PIRNV\x01` + type name + body. A bare cloudpickle stream starts with `0x80`, so values written before this change still read back. HMAC signing wraps the whole encoding, header included, so `allow_unsigned` and `Signer` behave exactly as before. Reading a native payload never unpickles, and the header can only select one of the registered native serializers. The encoder and decoder copy a large array's data once each, the same as pickle.

**`SubscribableStore`** (optional extension of `TapestryStore`, `pirn/backends/base/subscribable_store.py`)
- `subscribe(callback)` → token — fire callback on each new knot registration.
- `unsubscribe(token)` — remove subscription.

Adjacent layers interface: `Tapestry` holds references to all three stores. It passes them to `Engine.execute`. The engine writes to `DataStore` (via `ValuePersistence.persist`, which calls `data_store.put` unless the knot is `RECOMPUTE`) and reads from it only on replay, through `ReplaySession`. After a run, `history.record_run(run_result)` persists the full `RunResult` including all `KnotLineage` records.

### 3.5 Observability Layer

**Files:** `pirn/emitters/emitter.py`, `pirn/emitters/log.py`, `pirn/emitters/kafka.py`, `pirn/emitters/otel.py`, `pirn/emitters/valkey.py`, `pirn/emitters/webhook.py`

**Emitter protocol:**

```python
class Emitter(Protocol):
    async def on_status(self, event: StatusEvent) -> None: ...
    async def on_lineage(self, record: KnotLineage) -> None: ...
    async def on_run_result(self, result: RunResult) -> None: ...
```

**Subscription to StatusManager:**

The engine wires emitters to `RunContext.status` (a `StatusManager`) at the start of each run via `EmitterFanout.subscribe_emitters_to_status`. Because `StatusManager` fires subscribers synchronously but emitters are async, each subscriber wraps the emitter call in a fire-and-forget `asyncio.create_task`. Exceptions in emitters are swallowed so a broken emitter cannot abort a run.

**Lifecycle hooks:**

- `on_status` — fires on each knot state transition (RUNNING → SUCCEEDED/FAILED/SKIPPED). Fired synchronously during the admission loop via the StatusManager subscriber, in the order transitions actually happen.
- `on_lineage` — fired after `history.record_run()`, once per `KnotLineage` record in the `RunResult`.
- `on_run_result` — fired once per run, after `history.record_run()`.

**Built-in emitters:**

| Emitter | Transport | Phase |
|---------|-----------|-------|
| `LogEmitter` | Python `logging` | 2 |
| `KafkaEmitter` | `aiokafka` producer | 3 |
| `OpenTelemetryEmitter` | OTLP spans | 3 |
| `ValKeyEmitter` | ValKey pubsub | 3 |
| `WebhookEmitter` | HTTP POST | 3 |

### 3.6 Trigger Layer

**Files:** `pirn/triggers/trigger.py`, `pirn/triggers/cron.py`, `pirn/triggers/http.py`, `pirn/triggers/kafka.py`, `pirn/triggers/valkey.py`

**Trigger protocol:**

```python
class Trigger(Protocol):
    @property
    def name(self) -> str: ...
    def stream(self) -> AsyncIterator[RunRequest]: ...
    async def close(self) -> None: ...
```

**`trigger.run_forever(tapestry, *, on_result=None, on_error=None)`** (`pirn/triggers/trigger.py`):

Consumes `RunRequest`s from `trigger.stream()` and calls `tapestry.run(request)` for each. Calls `trigger.close()` on exit (normal, cancelled, or errored). Optional callbacks `on_result` and `on_error` are awaited if provided.

**Built-in triggers:**

| Trigger | Source |
|---------|--------|
| `CronTrigger` | Schedule-based; wraps `croniter` or similar |
| `WebhookTrigger` | Embedded HTTP server (webhook receiver) |
| `KafkaTrigger` | Kafka consumer; one `RunRequest` per message |
| `ValKeyTrigger` | ValKey pubsub subscriber |

### 3.7 YAML Loader Layer

**Files:** `pirn/yaml_loader/pipeline_loader.py`, `pirn/yaml_loader/specs/`

The YAML loader translates a pipeline definition file into a live `Tapestry`. It is an optional convenience layer; all pipeline constructions can be done programmatically.

---

## 4. Execution Model

### Complete Run Cycle

**Step 1: `tapestry.run(request)` called**

`Tapestry.run` (`pirn/tapestry.py:131`) accepts an optional `RunRequest` (auto-constructed if omitted). Key parameters:

- `terminals` — explicit terminal knots; defaults to `tapestry.terminals()`.
- `dispatcher` — per-run dispatcher override.
- `emitters` — per-run emitter list override; `None` uses tapestry defaults; `[]` disables.
- `extensible=True` — enables mid-run knot registration.

**Step 2: `Tapestry.terminals()` computed**

If no explicit terminals are passed, `Tapestry.terminals()` performs an O(n) scan: knots not referenced as a parent by any other knot in the store.

**Step 3: `Engine.execute()` — shed built, parameters bound**

`Engine.execute` (`pirn/engine/engine.py:46`):

1. `Shed.from_terminals(terminals)` — BFS walk + cycle check + index build.
2. `RunContext(run_id, terminals_requested, dispatcher_name, parameters)` — run-scoped state container holding the `StatusManager`, `ExceptionManager`, and lineage accumulator.
3. If `emitters` non-empty, subscribe each emitter's `on_status` to `ctx.status` via `EmitterFanout.subscribe_emitters_to_status`.
4. If `extensible_store`, subscribe `_on_new_knot` callback to the store.
5. Call `_execute_loop`.
6. In the `finally` block, unsubscribe from the store.

**Step 4: Admission loop — `_execute_loop`**

Inside `_execute_loop` (`pirn/engine/engine.py:105`):

1. `_bind_parameters(shed, ctx)` — for each `Parameter` knot in the shed, bind its value from `ctx.parameters` or its default. Raises `RuntimeError` for unbound parameters without defaults.
2. Build a `DependencyTracker` over the shed (unresolved-parent counts, levels, `shed.topological_order()` positions) and push the roots onto a `ReadyQueue`.
3. **Iteration:**
   a. Drain `pending_new` (mid-run extension).
   b. Pop every knot the `Admission` admits. Call `_decide()`: if the decision is `Skipped` or synthetic `Err`, record it immediately and release its children; otherwise materialize its inputs and create an `asyncio.Task`.
   c. If nothing is running, stop. Otherwise wait for the next task to report completion on the queue.
   d. For each completed task, collect `(result, parent_hashes, started_at, finished_at)`.
   e. Call `_rebind_err` to register the `ExceptionRecord` with the live `ExceptionManager`.
   f. If `Ok`: `ContentHasher.hash(result.value)` + `await data_store.put(hash, value)`.
   g. Update `ctx.status` state machine.
   h. Call `LineageRecorder.record_lineage` — builds a `KnotLineage` record and adds it to `ctx`.
   i. `tracker.resolve(knot)` — push the children that became ready onto the queue.
   j. Drain `pending_new` again (knots registered while that knot ran).
4. Sort `ctx.lineage`, the exception report, `skipped` and outputs by `(level, dispatched, topological index)`.

**Step 5: Per-knot `_decide()` (error policy)**

`_decide` (`pirn/engine/engine.py:384`) reads the error policy from `knot.config.error_policy` and inspects `results[parent_id]` for each parent edge:

- `REQUIRE_ALL_PARENTS`: any Err or Skipped → synthetic `Err`.
- `SKIP_IF_PARENT_FAILED`: any Err or Skipped → `Skipped`.
- `RECEIVE_ERRORS`: pass `Result` objects directly as inputs.

On a clean path (all parents `Ok`), the input dict is `{name: result.value for name, result in parent_results.items()}`.

**Step 6: `_dispatch_with_timing(knot, inputs)`**

```python
parent_hashes = {name: ContentHasher.hash(value) for name, value in inputs.items()}
started_at = datetime.now(UTC)
result = await self._dispatcher.dispatch(knot, inputs)
return result, parent_hashes, started_at
```

The dispatcher calls `knot(inputs)` (which calls `knot.__call__`, which calls `knot.process`). The result is wrapped in `Ok`/`Err`/`Skipped` by the knot itself.

**Step 7: Lineage capture per knot**

`LineageRecorder.record_lineage` (`pirn/engine/lineage_recorder.py`) builds a `KnotLineage`:

- `run_id`, `knot_id`, `knot_class` (fully-qualified class name).
- `knot_config_hash` = `ContentHasher.hash(knot.config.model_dump(mode="json"))`.
- `parent_input_hashes` = per-input content hashes captured before dispatch.
- `output_hash` = content hash of `Ok.value`, or `None`.
- `outcome` = `"ok"` | `"err"` | `"skipped"`.
- `error_record_id` — id from the `ExceptionManager` if `Err`.
- `skip_reason` — reason string if `Skipped`.
- `dispatcher` name.
- `started_at`, `finished_at` timestamps.

Records are accumulated in `ctx` (via `ctx.add_lineage(record)`).

**Step 8: `history.record_run()` called**

After the admission loop, `ctx.finalize(outputs)` builds the `RunResult`:

- `outputs: dict[str, Any]` — raw values for `Ok` knots.
- `lineage: list[KnotLineage]` — all per-knot records.
- `exceptions` — all `ExceptionRecord`s registered during the run.
- `status_events` — full state machine history from `StatusManager`.

`await history.record_run(run_result)` persists the result.

**Step 9: Emitter hooks fired**

After `history.record_run()` (so emitters see persisted state):

```python
for emitter in emitters:
    for record in run_result.lineage:
        await emitter.on_lineage(record)  # exceptions swallowed
    await emitter.on_run_result(run_result)  # exceptions swallowed
```

**Step 10: `RunResult` returned**

`tapestry.run()` returns the `RunResult` to the caller.

### Mid-Run Extension

With `extensible=True`, the engine subscribes to the store before the loop starts. Any knot registered with the tapestry while the run is in flight is appended to `pending_new`. Each time a knot completes, `_merge_new_knots` validates and merges them:

- A new knot whose parent already has a result is served from that result (the parent is not re-run).
- A new knot whose parent is neither resolved nor in the shed → `ShedError`.
- Newly arrived `Parameter` knots are bound immediately.
- The tracker starts counting the new knots' unresolved parents; a knot with none is ready at once.

This enables dynamic pipeline construction patterns such as generators that emit new knots based on the outputs of early knots.

### Distributed Dispatch

When a distributed dispatcher (Celery, Dask, Ray) is used, the engine's admission loop is unchanged. The difference is that `dispatcher.dispatch(knot, inputs)` submits the work to the remote scheduler and awaits the result. Each knot's children are scheduled as soon as that knot's result arrives.

See [Section 6](#6-distributed-execution) for serialization details.

---

## 5. Storage Backend Matrix

| Backend | TapestryStore | RunHistory | DataStore | SubscribableStore | Notes |
|---------|:---:|:---:|:---:|:---:|-------|
| `InMemoryStore` / `InMemoryHistory` / `InMemoryDataStore` | Y | Y | Y | Y | Default. Single-process, lost on exit. Thread-safe via locks. |
| `SQLiteStore` / `SQLiteHistory` | Y | Y | — | N | Single-host durable. Single-writer model; WAL mode recommended. |
| `PostgresStore` / `PostgresHistory` | Y | Y | — | Y | OLTP. Async via `asyncpg`. Connection pool required. |
| `DuckDBHistory` | — | Y | — | N | OLAP queries on lineage. Best as a read-replica target. |
| `LocalDiskDataStore` | — | — | Y | N | Single-host file-per-value storage. |
| `S3DataStore` | — | — | Y | N | Distributed object storage. Requires `aioboto3`. |
| `ValKeyStore` / `ValKeyDataStore` | Y | — | Y | Y | Low-latency. Requires `valkey-glide`. TTL support on DataStore. |

### Deployment Guidance

**Local development:**

Use all `InMemory*` defaults. No configuration required; data is lost when the process exits. Suitable for testing, notebooks, and CI pipelines where history persistence is not needed.

```python
t = Tapestry()  # all defaults: InMemoryStore, InMemoryHistory, InMemoryDataStore
```

**Single-host durable:**

```python
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.backends.sqlite.sqlite_store import SQLiteStore
from pirn.backends.local_disk_data_store import LocalDiskDataStore

t = Tapestry(
    store=SQLiteStore("pirn.db"),
    history=SQLiteHistory("pirn.db"),
    data_store=LocalDiskDataStore("/var/pirn/data"),
)
```

Suitable for scheduled batch jobs on a single machine. SQLite is the write path; `LocalDiskDataStore` handles arbitrary value sizes.

**Distributed OLTP:**

```python
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.postgres.postgres_store import PostgresStore
from pirn.backends.s3_data_store import S3DataStore

t = Tapestry(
    store=PostgresStore(dsn="postgresql://..."),
    history=PostgresHistory(dsn="postgresql://..."),
    data_store=S3DataStore(bucket="pirn-data", region="us-east-1"),
)
```

Multiple workers can share the same Postgres cluster and S3 bucket. Suitable for high-volume distributed runs (>1000/day) with durable lineage.

**Mixed OLTP/OLAP:**

```python
from pirn.backends.postgres.postgres_history import PostgresHistory
from pirn.backends.postgres.postgres_store import PostgresStore
from pirn.backends.duckdb_history import DuckDBHistory

# OLTP writes go to Postgres; OLAP reads hit DuckDB (e.g. against a read replica)
t = Tapestry(
    store=PostgresStore(dsn="..."),
    history=PostgresHistory(dsn="..."),  # write path
    # other Tapestry() constructor arguments as needed
)
# Separate read path for analytics:
analytics_history = DuckDBHistory("analytics.duckdb")
```

**Low-latency streaming:**

```python
from pirn.backends.valkey.valkey_data_store import ValKeyDataStore
from pirn.backends.valkey.valkey_store import ValKeyStore

t = Tapestry(
    store=ValKeyStore(host="localhost", port=6379),
    data_store=ValKeyDataStore(host="localhost", port=6379, ttl_seconds=3600),
)
```

ValKey (Redis-compatible) provides sub-millisecond get/put with optional TTL on data values. Suitable for streaming pipelines where data has a natural expiry.

---

## 6. Distributed Execution

### CeleryDispatcher

**File:** `pirn/engine/dispatchers/celery_dispatcher.py`

```python
from pirn.engine.dispatchers.celery_dispatcher import CeleryDispatcher

from pirn.backends.signer import Signer

# Driver side
dispatcher = CeleryDispatcher(broker_url="redis://localhost:6379/0",
                               backend_url="redis://localhost:6379/1",
                               signer=Signer.from_env())

# Worker side (in worker init module)
from celery import Celery
app = Celery("pirn", broker="redis://localhost:6379/0")
CeleryDispatcher.register_worker_task(app, signer=Signer.from_env())
```

**How it works:**

`CeleryDispatcher.dispatch(knot, inputs)` calls `app.send_task(PIRN_CELERY_TASK_NAME, args=(knot, dict(inputs)))` and bridges the blocking `async_result.get()` to async via `asyncio.to_thread`. The worker runs `asyncio.run(knot(inputs))` in a fresh event loop per task.

**Serialization:** Celery's default JSON serializer cannot handle arbitrary Knot objects, so tasks and results are pickles, and they pass through a broker and result backend that other parties may write to. With `signer=` the dispatcher (and `register_worker_task` on the worker) registers `SignedCelerySerializer`, which HMAC-signs each pickled body and verifies it before `pickle.loads`, and sets `task_serializer`, `result_serializer`, `accept_content` and `result_accept_content` to it alone; the serializer's name embeds the signer's `key_id`, so a worker accepts only messages signed with its own key, and a message whose content type claims plain pickle is refused by kombu before decoding. `allow_unsigned=True` (with `PIRN_ALLOW_UNSIGNED=1`) uses plain pickle and logs a warning. Knots must be pickle-serializable. This requires the knot class to be importable on the worker process — dynamic classes created by `@KnotFactory.knot` may need explicit `__module__` and `__qualname__` if they are not defined at module scope.

**What changes vs local:**

- Knots run in a separate OS process (the Celery worker).
- Worker processes must have `pirn` installed and the user's pipeline package importable.
- The admission-loop structure is unchanged; the engine still awaits each distributed task.
- Latency per knot increases by the round-trip to the broker + worker + result backend.

### DaskDispatcher

**File:** `pirn/engine/dispatchers/dask_dispatcher.py`

Submits knots via `client.submit(asyncio.run, knot, dict(inputs))` against a Dask `Client`. Serialization is via `cloudpickle` (Dask's default), which handles most Python objects including lambdas and locally-defined functions. Workers must have `pirn` importable.

Construction: `DaskDispatcher(client=<dask.distributed.Client>)` or `DaskDispatcher(scheduler_address="tcp://...")`.

### RayDispatcher

**File:** `pirn/engine/dispatchers/ray_dispatcher.py`

Submits knots as Ray remote tasks. Ray uses `cloudpickle` for serialization. Construction: `RayDispatcher()` (expects `ray.init()` to have been called by the application).

### Serialization Considerations

For all distributed dispatchers:

- **Knot classes defined at module scope** serialize reliably across processes.
- **`@KnotFactory.knot`-decorated functions at module scope** serialize reliably; `@KnotFactory.knot` preserves `__module__` and `__qualname__` from the wrapped function.
- **Lambdas and nested functions** in `selector`, `predicate`, or `combine` arguments (Branch, Gate, Aggregator) require cloudpickle (Dask/Ray) or explicit module-scope definitions (Celery).
- **Config values** must be serializable. Pydantic models, dicts, lists, and primitives work. Custom classes need `__reduce__` or cloudpickle.
- **Inputs at dispatch time** are already-resolved Python values (not Knot references). They are passed directly as `dict(inputs)` to the worker.

---

## 7. Streaming vs Trigger Architecture

### Conceptual Distinction

| Concept | Model | Driver | Lifecycle |
|---------|-------|--------|-----------|
| **Trigger** | Event → one full `RunRequest` | `Trigger.run_forever` | Async generator; external events create full parameter sets |
| **StreamingSource** | Source → one parameter value per tick | `StreamingSource.run_stream` | Async generator; source is the primary input |

A `Trigger` yields fully-formed `RunRequest` objects — the trigger author decides all parameter values for each run. A `StreamingSource` yields raw values that are bound to a single parameter name; the rest of the parameters come from `extra_parameters`.

### `Trigger.run_forever()` Loop

**File:** `pirn/triggers/trigger.py:run_forever`

```python
async for request in trigger.stream():
    result = await tapestry.run(request)
    if on_result:
        await on_result(request, result)
```

- `trigger.close()` is called in the `finally` block on any exit (including `asyncio.CancelledError`).
- `on_error` callback receives the original `RunRequest` and the exception.
- Cancellation: wrap in `asyncio.create_task()` and `task.cancel()`.

### `StreamingSource.run_stream()` Loop

**File:** `pirn/streaming/streaming_source.py:run_stream`

```python
async for value in source.stream():
    params = dict(base_params)
    params[source.parameter_name] = value
    request = RunRequest(parameters=params)
    result = await tapestry.run(request)
    if on_result:
        await on_result(value, result)
```

The source provides `parameter_name` (the knot id or parameter name to bind to). `extra_parameters` provides constants that appear in every tick's run.

- `source.close()` is called in `finally`.
- `on_error` receives the raw value and the exception.

### StreamingSource Protocol

```python
class StreamingSource(Protocol):
    @property
    def name(self) -> str: ...
    @property
    def parameter_name(self) -> str: ...
    def stream(self) -> AsyncIterator[Any]: ...
    async def close(self) -> None: ...
```

Built-in sources: `IterableStreamingSource` (wraps a Python iterable), `FileTailSource` (tails a file), `KafkaStreamingSource` (consumes a Kafka topic).

### StreamingSourceTrigger Adapter

**File:** `pirn/streaming/trigger_adapter.py`

`StreamingSourceTrigger` wraps a `StreamingSource` to implement the `Trigger` protocol. Each value from the source is converted to a `RunRequest` by binding `source.parameter_name = value`. This allows streaming sources to be driven by `Trigger.run_forever` without a custom driver.

---

## 8. YAML Pipeline Loader

**Files:** `pirn/yaml_loader/pipeline_loader.py`, `pirn/yaml_loader/specs/`

### Entry Point

```python
from pirn.yaml_loader.pipeline_loader import PipelineLoader

tapestry = PipelineLoader.load_yaml(
    yaml_text,
    tapestry=existing_tapestry,         # optional; new Tapestry() if omitted
    known_callables={"my_fn": my_fn},   # strict mode: map names to callables
)
```

### Node Types and YAML Shape

| Node Type | Spec Class | Key Fields |
|-----------|-----------|------------|
| `parameter` | `ParameterSpec` | `id`, `type_` (str builtin or dotted path), `default` (optional) |
| `source` | `SourceSpec` | `id`, `callable` (name or dotted path) |
| `knot` | `KnotSpec` | `id`, `callable`, `parents: {input_name: node_id}`, `config: {input_name: value}` |
| `sink` | `SinkSpec` | same as `KnotSpec` |
| `branch` | `BranchSpec` | `id`, `input` (node_id), `selector` (callable ref), `branches: [name, ...]` |
| `gate` | `GateSpec` | `id`, `input` (node_id), `predicate` (callable ref) |
| `map` | `MapSpec` | `id`, `over` (node_id), `each` (callable ref), `bind` (param name), `shared: {}` |
| `reduce` | `ReduceSpec` | `id`, `of` (node_id), `combine` (callable ref), `initial` (optional) |
| `aggregator` | `AggregatorSpec` | `id`, `parents: {}`, `combine` (callable ref) |

All node specs share common fields: `id`, `validate_io` (bool, default `true`), `error_policy` (string, default `"skip_if_parent_failed"`), `description`, `tags`.

Example YAML:

```yaml
allow_callable_refs: false
nodes:
  - id: user_id
    type: parameter
    type_: str

  - id: fetch_user
    type: knot
    callable: fetch_user
    parents:
      user_id: user_id

  - id: enrich
    type: knot
    callable: enrich_user
    parents:
      user: fetch_user
    config:
      timeout: 30
    error_policy: require_all_parents
```

### Strict vs Loose Mode

**`allow_callable_refs: false`** (strict, default):

All callable references (`callable`, `selector`, `predicate`, `combine`, `each`) must be keys in `known_callables`. The loader resolves them by lookup; no imports are performed. This is safe for user-provided YAML (e.g., from a database or API) because no arbitrary code can be imported.

**`allow_callable_refs: true`** (loose):

If a callable reference is not in `known_callables`, the loader treats it as a dotted import path and calls `importlib.import_module`. Example: `"myapp.transforms.enrich_user"` → imports `myapp.transforms` and gets attribute `enrich_user`.

**Security implication:** loose mode allows arbitrary code execution if the YAML is user-controlled. Only enable it for YAML authored by the same trust boundary as the runtime (e.g., checked-in pipeline files, not user-supplied API payloads).

### `known_callables`

A `Mapping[str, Any]` passed to `PipelineLoader.load_yaml`. Values can be:

- Plain callables (sync or async).
- `KnotFactory` instances (from `@KnotFactory.knot`).
- `Knot` subclasses.

The loader's `_resolve_callable` checks `known_callables` first, then falls back to dotted import if `allow_callable_refs=True`.

### Topological Ordering Algorithm

`_topo_order_specs` (`pirn/yaml_loader/pipeline_loader.py:89`) implements Kahn's algorithm on the YAML specs before any Python objects are constructed. This ensures each spec is built only after all its referenced parent specs. The algorithm uses sorted ready-queues for determinism, identical to `Shed.topological_order()`.

---

## 9. Extension Points

### 9.1 Custom Knot Subclasses

Subclass `Knot` and implement `async def process(self, ...) -> Any`:

```python
from pirn.core.knot import Knot
from pirn.core.optional import Optional
from pirn.core.knot_config import KnotConfig

class MyKnot(Optional, Knot):
    async def process(self, data: list[dict], threshold: float) -> list[dict]:
        return [r for r in data if r["score"] >= threshold]
```

Key rules:
- `process()` parameters must not use reserved names `_config` or `tapestry`.
- `VAR_POSITIONAL` (`*args`) and `VAR_KEYWORD` (`**kwargs`) parameters are ignored by the wiring system.
- Raising any exception from `process()` produces `Err`; the framework catches `BaseException`.
- Override `__call__` only for `BranchOutput`-style sentinel conversion (converting specific exceptions to `Skipped`).

### 9.2 Custom Backends

Implement the protocol(s) from `pirn/backends/__init__.py`. All three protocols are `@runtime_checkable`, so `isinstance(obj, TapestryStore)` works without subclassing.

**Custom TapestryStore:**

```python
class RedisStore:
    def register(self, knot: Knot) -> None: ...
    def get(self, knot_id: str) -> Knot | None: ...
    def all(self) -> list[Knot]: ...
    def snapshot(self) -> TapestrySnapshot: ...
```

Optionally implement `subscribe`/`unsubscribe` to support `extensible=True` mid-run extension.

**Custom DataStore:**

```python
class GCSDataStore:
    async def put(self, content_hash: str, value: Any) -> bool: ...  # False = declined
    async def get(self, content_hash: str) -> Any: ...
    async def has(self, content_hash: str) -> bool: ...
    async def scrub(self, content_hash: str) -> None: ...
```

Note: values are arbitrary Python objects. The store is responsible for serialization. The built-in serializing stores use `ValueCodec`: native `.npy` / Arrow IPC for arrays and frames, cloudpickle for everything else. `put` returns `True` once the value is written. Return `False` only to decline a value, for example one over your store's size limit; the engine then marks it for recompute on replay.

### 9.3 Custom Dispatchers

Implement `pirn/engine/dispatchers/dispatcher.py:Dispatcher`:

```python
class MyDispatcher:
    @property
    def name(self) -> str:
        return "MyDispatcher"

    async def dispatch(self, knot: Knot, inputs: Mapping[str, Any]) -> Result[Any]:
        # Submit knot to remote system, await result.
        ...
```

The dispatcher is passed to `Tapestry(dispatcher=...)` or `tapestry.run(dispatcher=...)` for per-run override.

### 9.4 Custom Emitters

Implement the Emitter protocol from `pirn/emitters/emitter.py`:

```python
class MetricsEmitter:
    async def on_status(self, event: StatusEvent) -> None:
        metrics.increment(f"pirn.knot.{event.knot_id}.{event.state}")

    async def on_lineage(self, record: KnotLineage) -> None:
        metrics.histogram("pirn.knot.duration_ms", record.duration_ms,
                          tags={"knot_id": record.knot_id})

    async def on_run_result(self, result: RunResult) -> None:
        metrics.gauge("pirn.run.knot_count", len(result.lineage))
```

Register via `tapestry.add_emitter(MetricsEmitter())` or pass to `Tapestry(emitters=[...])`.

Emitters must be safe to `await` concurrently and must not raise (exceptions are swallowed by the engine). Long-running emitter work should be scheduled as background tasks.

### 9.5 Custom Triggers

Implement `pirn/triggers/trigger.py:Trigger`:

```python
class SQSTrigger:
    @property
    def name(self) -> str:
        return "SQSTrigger"

    async def stream(self) -> AsyncIterator[RunRequest]:
        async for message in self._poll():
            yield RunRequest(parameters=json.loads(message.body))

    async def close(self) -> None:
        await self._client.close()
```

Drive with `trigger.run_forever(tapestry)`.

### 9.6 Custom StreamingSources

Implement `pirn/streaming/streaming_source.py:StreamingSource`:

```python
class WebSocketSource:
    @property
    def name(self) -> str: return "WebSocketSource"

    @property
    def parameter_name(self) -> str: return "event"

    async def stream(self) -> AsyncIterator[Any]:
        async for msg in self._ws:
            yield json.loads(msg)

    async def close(self) -> None:
        await self._ws.close()
```

Drive with `source.run_stream(tapestry, extra_parameters={...})`.

---

## 10. Mermaid Diagrams

### Component Dependency Diagram

```mermaid
graph TD
    subgraph User["User API"]
        KnotCls["Knot (ABC)\npirn/core/knot.py"]
        KnotDec["@KnotFactory.knot decorator\nKnotFactory"]
        Tap["Tapestry\npirn/tapestry.py"]
        KnotCfg["KnotConfig / ErrorPolicy\npirn/core/knot_config.py\npirn/core/error_policy.py"]
    end

    subgraph Graph["Pipeline Graph"]
        Shed["Shed\npirn/engine/shed.py"]
        Edge["Edge (Pydantic)"]
        Param["Parameter\npirn/core/parameter.py"]
    end

    subgraph Exec["Execution"]
        Engine["Engine\npirn/engine/engine.py"]
        LocalDisp["LocalDispatcher"]
        ThreadDisp["ThreadDispatcher"]
        CeleryDisp["CeleryDispatcher\npirn/engine/dispatchers/celery_dispatcher.py"]
        DaskDisp["DaskDispatcher\npirn/engine/dispatchers/dask_dispatcher.py"]
        RayDisp["RayDispatcher\npirn/engine/dispatchers/ray_dispatcher.py"]
    end

    subgraph Core["Core Primitives"]
        Result["Result (Ok/Err/Skipped)\npirn/core/result.py"]
        Lineage["KnotLineage\npirn/core/lineage.py"]
        Hashing["ContentHasher.hash\npirn/core/content_hasher.py"]
        Ctx["RunContext / RunRequest / RunResult\npirn/core/context.py"]
    end

    subgraph Storage["Storage Backends"]
        TapStore["TapestryStore protocol\npirn/backends/__init__.py"]
        RunHist["RunHistory protocol"]
        DataSt["DataStore protocol"]
        InMem["InMemory*\npirn/backends/in_memory.py"]
        SQLite["SQLite*\npirn/backends/sqlite.py"]
        PG["Postgres*\npirn/backends/postgres.py"]
        DDB["DuckDBHistory\npirn/backends/duckdb.py"]
        Valkey["Valkey*\npirn/backends/valkey.py"]
        S3["S3DataStore\npirn/backends/s3.py"]
        Disk["LocalDiskDataStore\npirn/backends/disk.py"]
    end

    subgraph Obs["Observability"]
        Emitter["Emitter protocol\npirn/emitters/emitter.py"]
        LogE["LogEmitter"]
        KafkaE["KafkaEmitter"]
        OtelE["OpenTelemetryEmitter"]
        WbhkE["WebhookEmitter"]
    end

    subgraph Trig["Triggers"]
        TrigProto["Trigger protocol\npirn/triggers/trigger.py"]
        RunForever["Trigger.run_forever()"]
        CronT["CronTrigger"]
        HttpT["WebhookTrigger"]
        KafkaT["KafkaTrigger"]
    end

    subgraph Stream["Streaming"]
        SrcProto["StreamingSource protocol\npirn/streaming/streaming_source.py"]
        RunStream["StreamingSource.run_stream()"]
        IterSrc["IterableSource"]
        FileSrc["FileTailSource"]
        KafkaSrc["KafkaStreamingSource"]
        TrigAdapt["StreamingSourceTrigger\npirn/streaming/trigger_adapter.py"]
    end

    subgraph YAML["YAML Loader"]
        Loader["PipelineLoader.load_yaml()\npirn/yaml_loader/pipeline_loader.py"]
        Spec["PipelineSpec\npirn/yaml_loader/spec.py"]
    end

    Tap --> TapStore
    Tap --> RunHist
    Tap --> DataSt
    Tap --> Engine
    Tap --> Emitter

    Engine --> Shed
    Engine --> Ctx
    Engine --> Lineage
    Engine --> Hashing
    Engine --> DataSt
    Engine --> RunHist
    Engine --> LocalDisp
    Engine --> ThreadDisp
    Engine --> CeleryDisp
    Engine --> DaskDisp
    Engine --> RayDisp

    Shed --> Edge
    Shed --> KnotCls

    KnotCls --> KnotCfg
    KnotCls --> Result
    KnotCls --> Param

    InMem --> TapStore
    InMem --> RunHist
    InMem --> DataSt
    SQLite --> TapStore
    SQLite --> RunHist
    PG --> TapStore
    PG --> RunHist
    DDB --> RunHist
    Valkey --> TapStore
    Valkey --> DataSt
    S3 --> DataSt
    Disk --> DataSt

    LogE --> Emitter
    KafkaE --> Emitter
    OtelE --> Emitter
    WbhkE --> Emitter

    RunForever --> TrigProto
    CronT --> TrigProto
    HttpT --> TrigProto
    KafkaT --> TrigProto

    RunStream --> SrcProto
    IterSrc --> SrcProto
    FileSrc --> SrcProto
    KafkaSrc --> SrcProto
    TrigAdapt --> TrigProto
    TrigAdapt --> SrcProto

    Loader --> Spec
    Loader --> Tap
    Loader --> KnotCls
```

### Execution Flow Sequence Diagram

```mermaid
sequenceDiagram
    participant U as User Code
    participant T as Tapestry
    participant E as Engine
    participant S as Shed
    participant D as Dispatcher
    participant K as Knot.__call__
    participant DS as DataStore
    participant H as RunHistory
    participant EM as Emitter

    U->>T: await tapestry.run(RunRequest)
    T->>T: terminals() → [Knot, ...]
    T->>E: engine.execute(terminals, request, history, data_store, emitters)
    E->>S: Shed.from_terminals(terminals)
    S-->>E: Shed (BFS + cycle check)
    E->>E: RunContext(run_id, parameters, ...)
    E->>EM: subscribe on_status to StatusManager

    loop Admission loop
        E->>E: _bind_parameters(shed, ctx)
        E->>E: DependencyTracker(shed)
        E->>E: pop admitted knots from the ReadyQueue

        loop Per ready knot
            E->>E: _decide(knot, results) → inputs | Skipped | Err
            alt inputs resolved
                E->>E: asyncio.create_task(_dispatch_with_timing)
                E->>E: parent_hashes = {name: ContentHasher.hash(value)}
                E->>D: dispatcher.dispatch(knot, inputs)
                D->>K: await knot(inputs)
                K->>K: validate_inputs (TypeAdapters)
                K->>K: await knot.process(**kwargs)
                K-->>D: Ok(value) | Err(record)
                D-->>E: Result
                E->>E: _rebind_err → ExceptionManager.record()
                E->>DS: await data_store.put(content_hash, value) (unless RECOMPUTE)
                E->>EM: StatusManager fires → on_status (async task)
            else Skipped or synthetic Err
                E->>E: record directly, no dispatch
            end
            E->>E: LineageRecorder.record_lineage → KnotLineage → ctx.add_lineage()
        end

        E->>E: tracker.resolve(knot) → ready children
        opt extensible mode
            E->>E: merge pending_new knots
        end
    end

    E->>E: ctx.finalize(outputs) → RunResult
    E->>H: await history.record_run(RunResult)
    loop Per emitter
        E->>EM: await emitter.on_lineage(record) × N
        E->>EM: await emitter.on_run_result(RunResult)
    end
    E-->>T: RunResult
    T-->>U: RunResult
```

### Backend Selection Decision Tree

```mermaid
flowchart TD
    Start([New deployment]) --> Q1{Need durability?}
    Q1 -->|No| InMem["InMemory* (default)\nAll three stores in-memory\nLost on process exit"]
    Q1 -->|Yes| Q2{Single host?}

    Q2 -->|Yes| Q3{Need OLAP lineage queries?}
    Q3 -->|No| SQLiteStack["SQLiteStore + SQLiteHistory\n+ LocalDiskDataStore\nSimple, single-file, WAL mode"]
    Q3 -->|Yes| MixedSQLite["SQLiteStore + DuckDBHistory\n+ LocalDiskDataStore\nFast analytics on lineage"]

    Q2 -->|No, distributed| Q4{Data value size?}
    Q4 -->|Small to medium| Q5{Need low latency?}
    Q5 -->|Yes| ValkeyStack["PostgresStore + PostgresHistory\n+ ValKeyDataStore\nDurable lineage + fast values\nValKey TTL for auto-expiry"]
    Q5 -->|No| PGStack["PostgresStore + PostgresHistory\n+ LocalDiskDataStore\nFull OLTP stack"]

    Q4 -->|Large objects| S3Stack["PostgresStore + PostgresHistory\n+ S3DataStore\nScalable object storage\nMultipart upload for large values"]

    Q4 -->|Analytics focus| OLAPStack["PostgresStore + DuckDBHistory\n+ S3DataStore\nWrite via Postgres\nRead via DuckDB replica\nValues in S3"]
```

---

## Appendix: Key File Reference

| File | Role |
|------|------|
| `pirn/core/knot.py` | `Knot` ABC, `Optional` mixin, `@KnotFactory.knot` decorator, `KnotFactory`, `_pending_record` |
| `pirn/core/knot_config.py` | `KnotConfig` |
| `pirn/core/error_policy.py` | `ErrorPolicy` enum |
| `pirn/core/run_request.py`, `pirn/core/run_result.py`, `pirn/core/run_context.py` | `RunRequest`, `RunResult`, `RunContext` |
| `pirn/core/content_hasher.py` | `ContentHasher` (`.hash()`, `._canonicalise()`) |
| `pirn/core/unhashable_error.py` | `UnhashableError` |
| `pirn/core/lineage.py` | `KnotLineage` Pydantic model |
| `pirn/core/parameter.py` | `Parameter` knot (external input binding) |
| `pirn/core/result.py` | `Ok`, `Err`, `Skipped` |
| `pirn/tapestry.py` | `Tapestry`, `_CURRENT_TAPESTRY` ContextVar, `Tapestry.current()` |
| `pirn/engine/engine.py` | `Engine`, admission loop, `_decide`, `_dispatch_with_timing` |
| `pirn/engine/lineage_recorder.py` | `LineageRecorder` (`record_lineage`, `config_hash`) |
| `pirn/engine/emitter_fanout.py` | `EmitterFanout` (`subscribe_emitters_to_status`, `handle_emitter_error`) |
| `pirn/engine/scheduling/` | `DependencyTracker` (readiness, levels, reporting order), `ReadyQueue` |
| `pirn/engine/admission/` | `Admission`, `UnboundedAdmission`, `AdmissionTicket` |
| `pirn/engine/shed/shed.py` | `Shed`, `CycleDetector`, BFS construction, topological sort |
| `pirn/engine/shed/edge.py` | `Edge` |
| `pirn/engine/shed/shed_error.py` | `ShedError` |
| `pirn/engine/dispatchers/dispatcher.py` | `Dispatcher` protocol, `LocalDispatcher`, `ThreadDispatcher` |
| `pirn/engine/dispatchers/celery_dispatcher.py` | `CeleryDispatcher`, `CeleryDispatcher.register_worker_task` |
| `pirn/engine/dispatchers/dask_dispatcher.py` | `DaskDispatcher` |
| `pirn/engine/dispatchers/ray_dispatcher.py` | `RayDispatcher` |
| `pirn/backends/__init__.py` | `TapestryStore`, `RunHistory`, `DataStore` protocols, `TapestrySnapshot` |
| `pirn/backends/in_memory/` | `InMemoryStore`, `InMemoryHistory`, `InMemoryDataStore` |
| `pirn/backends/sqlite/` | `SQLiteStore`, `SQLiteHistory` |
| `pirn/backends/postgres/` | `PostgresStore`, `PostgresHistory` |
| `pirn/backends/duckdb.py` | `DuckDBHistory` |
| `pirn/backends/valkey/` | `ValKeyStore`, `ValKeyDataStore` |
| `pirn/backends/s3.py` | `S3DataStore` |
| `pirn/backends/disk.py` | `LocalDiskDataStore` |
| `pirn/backends/base/subscribable_store.py` | `SubscribableStore` protocol |
| `pirn/emitters/emitter.py` | `Emitter` protocol |
| `pirn/triggers/trigger.py` | `Trigger` protocol, `Trigger.run_forever()` |
| `pirn/streaming/streaming_source.py` | `StreamingSource` protocol, `StreamingSource.run_stream()` |
| `pirn/streaming/trigger_adapter.py` | `StreamingSourceTrigger` |
| `pirn/core/map.py`, `pirn/core/zip_map.py`, `pirn/core/dict_map.py` | `Map`, `ZipMap`, `DictMap` — fan-out markers |
| `pirn/nodes/branch/` | `Branch`, `BranchOutput` — selector routing |
| `pirn/nodes/gate/` | `Gate` — predicate-based pass/skip |
| `pirn/nodes/reduce_.py` | `Reduce` — sequential fold over a collection |
| `pirn/nodes/aggregator.py` | `Aggregator` — multi-parent combine |
| `pirn/nodes/source.py` | `Source` — no-parent producer |
| `pirn/nodes/sink.py` | `Sink` — return-none consumer |
| `pirn/yaml_loader/pipeline_loader.py` | `PipelineLoader.load_yaml()`, `_topo_order_specs`, `_resolve_callable` |
| `pirn/yaml_loader/specs/` | `PipelineSpec`, all `*Spec` models |
| `pirn/knot_diff.py` | `KnotDiff.replay_run()`, `KnotDiff.compare_runs()`, `KnotDiff` |
| `pirn/check/` | `TapestryValidator.validate()`, `tapestry-check` CLI, `ValidationResult`, `ValidationIssue` |
| `pirn/managers/exception_manager.py`, `pirn/managers/exception_record.py`, `pirn/managers/rebindable_exception.py` | `ExceptionRecord`, `ExceptionManager`, `RebindableException` |
| `pirn/managers/status_manager.py`, `pirn/managers/knot_state.py`, `pirn/managers/status_event.py` | `StatusManager`, `KnotState`, `StatusEvent` |
