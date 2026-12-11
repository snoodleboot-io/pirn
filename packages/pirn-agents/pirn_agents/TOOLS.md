# Base Tool Library (PAE-F6)

A curated set of production-grade tools agents can use out of the box — the
"batteries" for the batteries-included runtime. Since the ADR "agents speaks
core" (WS1) **a tool is a `Knot` class**: `Tool(Knot)` declares its call
arguments on `process()`, derives its provider-neutral JSON schema from that
signature (`Tool.declaration()` → `input_json_schema()`), and one call is one
tool knot the engine runs — with its own `Ok | Err | Skipped`, lineage row,
timeout, retry and concurrency group. Optional backends (`httpx`, `aiosqlite`)
are imported lazily at call time, so `import pirn_agents` stays backend-free.

## The shape of a tool

```python
from typing import Annotated, Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pydantic import Field

from pirn_agents.tools.tool import Tool


class RetrieverTool(Tool):
    """Retrieve the most relevant stored records for a query, ranked by similarity."""

    tool_name: ClassVar[str] = "retriever"          # default: snake_case of the class name

    def __init__(self, *, query: Knot | str, store: Knot | MemoryStore,
                 top_k: Knot | int = 5, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(query=query, store=store, top_k=top_k, _config=_config, **kwargs)

    async def process(
        self,
        query: Annotated[str, Field(description="The retrieval query.")],
        store: MemoryStore,                          # a collaborator, bound once
        top_k: Annotated[int, Field(description="Number of results.")] = 5,
        **_: Any,
    ) -> Mapping[str, Any]:
        ...
```

* The description shown to the model is the class docstring's first paragraph;
  argument descriptions come from `Annotated[..., Field(description=...)]`.
* Collaborators (stores, clients, providers) are ordinary inputs that are
  **bound once** into a capability: `RetrieverTool.bind(store=my_store)`.
  Bound inputs are hidden from the declaration; `.defaults(top_k=3)` keeps an
  input callable but shows the default; `.named("search_notes", description=...)`
  renames the capability.
* `Tool.bind(...)` / `Tool.factory()` return a `ToolFactory` — the *capability*
  value a `Toolset` holds (a `KnotFactory` + declaration + facets:
  `permissions`, `requires_approval()`, `streaming`, `stateful`).
  `ToolFactory.for_call(call)` constructs the tool knot for one `ToolCall`
  inside the current tapestry; `ToolFactory.run_call(call)` runs one call in
  a throwaway tapestry and returns its `Result`.
* `@ToolDecorator.decorate` on a function is `@KnotFactory.knot` plus a declaration; `McpTool` is
  `KnotFactory.from_schema` over the remote tool's schema; an agent is a tool
  through `AgentTool` (`agent.as_tool()`), whose nesting guard is core's
  `RunNesting`.

## Tool catalog

| Tool | Class | Backend / extra | Notes |
|------|-------|-----------------|-------|
| `calculator` | `CalculatorTool` | none (stdlib) | AST-based safe arithmetic; no `eval`/`exec` |
| `read_file` / `write_file` / `list_dir` / `glob` | `ReadFileTool` … | none (stdlib) | root-scoped, traversal + symlink guarded |
| `web_search` | `WebSearchTool` | injected `SearchBackend` | vendor-neutral search |
| `http_request` | `HttpRequestTool` | `web` (`httpx`) | SSRF guard, size cap |
| `private_http_request` | `PrivateHttpRequestTool` | `web` (`httpx`) | size cap (private reach opted in by class) |
| `html_to_text` | `HtmlToTextTool` | none (stdlib) | strips scripts/styles, output cap |
| `sql_query` | `SqlQueryTool` | injected `SqlConnector` | read-only guard + row cap |
| `sql_write` | `ReadWriteSqlQueryTool` | injected `SqlConnector` | row cap (writes opted in by class) |
| `python_exec` / `shell` | `PythonExecTool` / `ShellTool` | injected `SandboxExecutor` | **opt-in, off by default** |
| `retriever` | `RetrieverTool` | injected `MemoryStore` (F4) | ranked retrieval |
| `rag` | `RagTool` | `MemoryStore` + `LLMProvider` | RAG-as-a-tool |
| `McpTool` | re-exported (F5) | `mcp` | remote MCP tool as a first-class base tool |

## Toolset bundles

Factory functions in `pirn_agents.tools.bundles` group related tools with sane
defaults. They only *bind* capabilities, so importing them triggers no backend
imports:

```python
from pirn_agents.tools.bundles import Bundles

tools = Bundles.calculator_toolset() + Bundles.web_toolset() + Bundles.filesystem_toolset(root="/srv/workspace")
```

`Toolset` maps a name to a `ToolFactory` (a `Tool` class, a bound factory, a
`@ToolDecorator.decorate` function or a configured knot are all normalised through
`ToolFactory.of`). It supports `+` / `merge` (unique names re-checked),
`get(name)`, iteration, and `schema()` (provider-neutral declaration list).

## Registering a Toolset with a ReActLoop

```python
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.tools.bundles import Bundles
from pirn_agents.specializations.react.react_loop import ReActLoop
from pirn_agents.types.messaging.agent_message import AgentMessage

toolset = Bundles.calculator_toolset() + Bundles.retrieval_toolset(store=my_store)

with Tapestry() as tapestry:
    ReActLoop(
        messages=(AgentMessage(role="user", content="What is 21 * 2?"),),
        llm=my_llm_provider,          # any LLMProvider — provider-neutral
        tools=tuple(toolset),
        max_iterations=6,
        _config=KnotConfig(id="loop"),
    )
run = await tapestry.run(RunRequest())
response = run.outputs["loop"]        # AgentResponse
```

Under F1 schema-based tool calling, a batch of `ToolCall`s is dispatched through
`ParallelToolExecutor` — a `NestedRunKnot` that runs one tool knot per call
under the `"tools"` concurrency group (capped at the resolved `max_concurrency`), with per-knot `timeout` and
`retry=KnotRetryPolicy(...)` — and `ToolCallCodec` turns the run's `Result`s
back into the model's tool-result messages. A single call is a `ToolInvocation`
knot. The text ReAct loop supplies each action input as `{"input": ...}`;
single-argument base tools accept that as an alias for their canonical
parameter, so the same tool works both ways. `ToolResult` is the model-facing
*view* of a call's `Result` — its `outcome` is that `Result`, and its `status`
is a string derived from it (`"ok"`, `"error"`, `"timeout"`, `"skipped"`) —
built by `ToolResult.from_result(call_id, result, lineage)`.

## Replay identity

A capability used as a knot input (`ToolInvocation(tool=...)`, a `Toolset`, a
`RouteCandidate`) is part of that knot's replay key. Replay compares the key, so
it decides whether a recorded tool call can be served instead of running the tool
again in another process.

A `ToolFactory` is **content-identified** when its tool class has a unique,
process-independent name and every bound input and default has a *declared*
identity: plain data (`None`, `bool`, `int`, `float`, `str`, `bytes`, and lists,
tuples, sets and str-keyed dicts of those), a value whose type defines
`__pirn_canonical__`, or a pydantic model with no private attributes, excluded
fields or custom serialisers whose fields are themselves declared. Its hash
then covers the class reference, the declared name, description and parameters,
and the content hash of each bound input and default. Equal capabilities hash
equal in every process, so their recorded calls replay.

A bound store, index, client, dataclass or other object without
`__pirn_canonical__` keeps the capability identity-keyed, because its content
hash would only be its audit summary (a `SimilarityIndex` audits as its size)
and two different collaborators would hash equal. A connector defines
`__pirn_canonical__` as its per-instance identity token, so a capability bound
to one also never replays in another process. Anything else is
**identity-keyed**: its hash is unique to the instance and the process, so replay
elsewhere refuses (`ReplayMismatchError`). That is the safe direction for any
capability whose behaviour depends on something the hash can't see.

| Capability | Identity |
|------------|----------|
| `CalculatorTool`, `HtmlToTextTool`, `HttpRequestTool` and any other named `Tool` class | content: class, declaration, bound inputs |
| `ReadFileTool` / `WriteFileTool` / `ListDirTool` / `GlobTool` | content, with `root` hashed as the strictly resolved absolute directory |
| `HttpRequestTool.bind(client=...)` or `resolver=...` | identity (an injected client has no content form) |
| `ExtractionTool` | content: its declaration is its whole config |
| `@ToolDecorator.decorate` functions | content, under the conditions below |
| `AgentTool`, `McpTool`, `StubTool` | identity |
| A capability bound to a connector, store, index, client or session (`RetrieverTool`, `SqlQueryTool`, `PythonExecTool`, …) | identity |
| A class defined inside a function (`<locals>`), a shadowed class, a file-less `__main__` class, or a class generated around a callable (`schema_declared_class`, `@KnotFactory.knot`) | identity |

A decorated function is content-identified only when all of these hold:

- It is a plain function that its module still binds by name. A lambda, a
  `<locals>` closure, a bound method, a `functools.partial`, a callable object, or
  a shadowed definition stays identity-keyed.
- It has no closure and no `__wrapped__`, so a `functools.wraps` decorator (which
  copies the qualname and can hide config in its closure) keeps the tool
  identity-keyed.
- Every default argument value is plain data (`None`, `bool`, `int`, `float`,
  `str`, or lists, tuples and str-keyed dicts of those), and the defaults are
  hashed. A signature-derived declaration already shows them, but an
  `args_model` tool declares the model's schema, so a default on a parameter
  beside the model appears nowhere else.
- Any `args_model` has a unique name.
- Any injected `state` defines `__pirn_canonical__`, so its author has declared
  what identifies it. Plain state, such as a dict or a connection, keeps the tool
  identity-keyed.
- If it is defined in `__main__`, the running script has a file. The resolved
  absolute script path is part of the identity, so a different script defining
  the same name refuses. A REPL, notebook or `python -c` stays identity-keyed.

`Toolset` and `RouteCandidate` hash through their capabilities' own identities;
their audit forms (tool names) are unchanged.

Accepted limits: the function or `process()` body and any module globals it reads
are not hashed. An edited body, or a changed global, at an unchanged module path or
script path still matches and serves the older result, the same as for any knot.
`HttpRequestTool` doesn't hash the proxy or TLS settings `httpx` reads from the
environment.

Known gap, tracked in core as **PIR-887**: everything above is the identity of a
capability *held as a value*. A tool *call* wired directly into a graph
(`factory.for_call(call)`, a fan-out) is an ordinary knot, and core replay
matches it by knot id and compares only its `KnotConfig` hash, its parent input
hashes and the hash of its literal inputs (the bound ones plus the call's
arguments). It compares neither the knot class nor closure state, so replaying a
recording at the same call id is served when the class was swapped (`Add` for
`Mul`), when a `@ToolDecorator.decorate(state=...)` or `functools.wraps` closure
holds different config, and it hashes a bound `root` as the literal string, not
the directory it resolves to. None of these refuse until PIR-887 lands.

**Rules for a hook that narrows the hash:**

1. A `Tool` class may override the classmethod `content_identity(bound)` to
   normalise its bound inputs (the filesystem tools resolve `root`). It must return
   every key it was given; a mapping with other keys, or `None`, keeps the
   capability identity-keyed.
2. A `ToolFactory` subclass is identity-keyed until it defines `_content_form`
   itself; the base form is not inherited.
3. Never return a credential, token, header, or URL userinfo/query string.
4. Add a case to `tests/tools/test_tool_identity_gate.py`. The gate varies each
   input and fails if the hash doesn't change. It also fails for any class in the
   workspace that defines either hook without a case, and for any `ToolFactory`
   subclass that neither declares `_content_form` nor is listed as intentionally
   identity-keyed.

## Security notes

### Human approval (`ToolPermissions.approval_required`)

A capability whose `permissions = ToolPermissions(approval_required=True)`
needs a human (or a policy engine) to approve each call before it runs:

```python
from pirn_agents.agent.approval_hook import ApprovalHook

class SlackPrompt(ApprovalHook):
    async def request_approval(self, *, tool_name: str, arguments: Mapping[str, Any]) -> bool:
        return await ask_a_human(tool_name, arguments)   # your policy/UI here

# any of the six call sites accepts approval_hook=...
factory.for_call(call, approval_hook=SlackPrompt())
```

`ToolFactory.for_call` (and therefore `ToolInvocation`, `ParallelToolExecutor`,
`ParallelToolCaller`, `ToolChain`, `ReActStepExecutor` — every place a tool
knot is constructed for a call) wires a
`pirn_agents.agent.tool_approval_check.ToolApprovalCheck` (a core `Check`)
behind a core `Gate` in front of the call whenever the capability requires
approval; an unrestricted capability is never gated at all, so this costs
nothing when unused. **A denial is a core `Skipped`, not an error:** the
tool's own `process()` is never invoked, and the `ToolResult` view a caller
or the model reads back has a `Skipped` `outcome`, `status == "skipped"`, and
`error = "call skipped: approval denied"` — the model is told the call was
skipped, not that it failed. The raw lineage says the same: core's `Gate`
records the check's `skip_reason`, `"approval_denied"`, on its own row and the
engine propagates it to the tool knot's row (PIR-872). Passing no `approval_hook` uses the base
`ApprovalHook`, which auto-approves — the zero-cost default until a human-
in-the-loop surface is wired in.

### Filesystem
All paths resolve against the bound `root`; absolute paths, `..` traversal, and
symlink components are rejected, and reads/listings/globs are capped. Symlinks that
would escape the root are excluded from `glob` results.

### Web (`http_request`)
Before any request the target hostname is resolved and rejected if it lands on a
private, loopback, link-local, reserved, or multicast IP (this blocks the cloud
metadata endpoint). The response body is streamed and truncated at `max_bytes`.

The egress policy is the **class**, never a call argument (PIR-817): while
`allow_private` and `allowed_hosts` were inputs they were part of the declaration
the model reads, so a call carrying `allow_private: true` reached the loopback
interface.

| Capability | Class | Reaches |
|---|---|---|
| `http_request` | `HttpRequestTool` | public hosts only |
| `private_http_request` | `PrivateHttpRequestTool` | private/loopback too |

An allowlisted deployment declares its own subclass:

```python
from typing import ClassVar
from pirn_agents.tools.web.http_request_tool import HttpRequestTool

class PartnerApiFetch(HttpRequestTool):
    """Fetch a document from the partner API."""

    tool_name: ClassVar[str] = "partner_api_fetch"
    _allowed_hosts: ClassVar[tuple[str, ...] | None] = ("api.partner.example",)
```

`Bundles.web_toolset(fetch_tool=PartnerApiFetch)` offers it in place of the default.

### `sql_query` — configuration and read-only guarantees
Bind it to a `SqlConnector` and its policy:

```python
import sqlite3
from pirn_agents.tools.sql.sql_query_tool import SqlQueryTool
from pirn_agents.tools.sql.sqlite_connector import SqliteConnector

conn = sqlite3.connect("app.db", check_same_thread=False)   # runs on a worker thread
tool = SqlQueryTool.bind(connector=SqliteConnector(connection=conn), max_rows=500)
```

- **`SqlQueryTool`** rejects any statement that is not a single `SELECT`/`WITH`,
  and rejects stacked statements and DML/DDL keywords (`INSERT`, `UPDATE`,
  `DELETE`, `DROP`, `ALTER`, `CREATE`, `PRAGMA`, …). Writing is opted into by
  offering `ReadWriteSqlQueryTool` (`sql_write`) instead — the guard is the class,
  never a call argument, so a call carrying `read_only: false` cannot turn a read
  capability into a write one (PIR-817).
- **`max_rows`** caps returned rows; the result carries `truncated=True` when hit.
- **Parameters** are passed positionally to the driver (parameterized queries).
- **Async driver:** `AiosqliteConnector` lazily imports `aiosqlite`
  (`pip install "pirn-agents[sql]"`); the stdlib `SqliteConnector` needs no extra.

> **Scope of the write guard.** The read-only check is a conservative *syntactic*
> guard, not a full SQL parser, and not a substitute for database permissions. For
> untrusted input, also connect with a least-privilege, read-only database role.

### Sandbox (`python_exec` / `shell`) — OD-1
Code/command execution is **opt-in and disabled by default**. Tools bound to a
`SandboxExecutor` raise `SandboxDisabledError` unless it was constructed with
`enabled=True`:

```python
from pirn_agents.tools.bundles import Bundles
from pirn_agents.tools.sandbox.sandbox_executor import SandboxExecutor

executor = SandboxExecutor(enabled=True, timeout=5.0, max_output_bytes=65536)
tools = Bundles.sandbox_toolset(executor=executor)
```

The default `SubprocessSandboxBackend` enforces a **hard timeout** (killing the
child's whole process group) and **output truncation**. It does *not* provide
filesystem/network/syscall isolation — a subprocess runs with the host process's
privileges. For untrusted code, inject a stronger `SandboxBackend`
(container/VM/gVisor). This is why the sandbox is opt-in.
