"""Worker process for the two-interpreter declared-resource tool replay test (PIR-851).

Run as a script, never imported by the suite::

    python _declared_identity_replay_worker.py <record|replay> <workdir> <scenario> [...]

Each scenario wires one resource-backed tool call (``ToolInvocation``) over
``SQLiteHistory(<workdir>/<scenario>/h.db)`` and
``LocalDiskDataStore(<workdir>/<scenario>/values)``. ``record`` runs it and stores
the run id; ``replay`` loads that run in *this* process and runs the same graph
with ``replay=``. The worker prints one JSON object mapping each scenario to its
outcome.

Every resource is rebuilt from scratch in each process, so nothing but a declared
identity can make the two processes' hashes agree. A scenario name says how the
resources are declared:

* ``*_declared`` — every resource declares the same identity in both processes;
* ``*_redeclared`` — the replaying process declares a different identity;
* ``*_undeclared`` — a resource is left undeclared (for ``rag``, the provider;
  its store is always declared).

Every real execution of a resource (a query, a search, an LLM call, an MCP call, a
sandbox run) appends a line to ``<workdir>/invocations.log``, so the parent can
tell a served replay from a re-execution across the process boundary.
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import sys
from collections.abc import AsyncIterator, Mapping, Sequence
from pathlib import Path
from typing import Any

from pirn.backends.local_disk_data_store import LocalDiskDataStore
from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.declarable_resource import DeclarableResource
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.recording.replay_error import ReplayError
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry

from pirn_agents.llm.llm_provider import LLMProvider
from pirn_agents.llm.stream_delta import StreamDelta
from pirn_agents.mcp.mcp_client import McpClient
from pirn_agents.mcp.mcp_tool import McpTool
from pirn_agents.memory.stores.memory_store import MemoryStore
from pirn_agents.tools.agent_tool import AgentTool
from pirn_agents.tools.retrieval.rag_tool import RagTool
from pirn_agents.tools.retrieval.retriever_tool import RetrieverTool
from pirn_agents.tools.sandbox.python_exec_tool import PythonExecTool
from pirn_agents.tools.sandbox.sandbox_backend import SandboxBackend
from pirn_agents.tools.sandbox.sandbox_executor import SandboxExecutor
from pirn_agents.tools.sandbox.sandbox_result import SandboxResult
from pirn_agents.tools.sql.sql_query_tool import SqlQueryTool
from pirn_agents.tools.sql.sqlite_connector import SqliteConnector
from pirn_agents.tools.tool_call import ToolCall
from pirn_agents.tools.tool_invocation import ToolInvocation
from pirn_agents.tools.web.search_backend import SearchBackend
from pirn_agents.tools.web.web_search_tool import WebSearchTool
from tests.agent_tool_doubles import StubAgent
from tests.mcp.stub_mcp import StubMcpTransport


def _log_invocation(label: str) -> None:
    """Append ``label`` to the shared invocation log named by the environment."""
    with Path(os.environ["PIRN_REPLAY_WORKDIR"], "invocations.log").open("a") as handle:
        handle.write(f"{label}\n")


class LoggedSqlite(SqliteConnector):
    """A sqlite connector that logs every query it really runs."""

    async def execute(
        self, query: str, parameters: Sequence[Any] | None = None
    ) -> tuple[Sequence[str], Sequence[Sequence[Any]]]:
        _log_invocation("sql_query")
        return await super().execute(query, parameters)


class LoggedMcpTransport(StubMcpTransport):
    """The in-memory MCP server, logging every ``tools/call`` it really serves."""

    async def send(self, message: Mapping[str, Any]) -> None:
        if message.get("method") == "tools/call":
            _log_invocation("mcp_call")
        await super().send(message)


class FixtureStore(MemoryStore):
    """A memory store holding two fixed documents."""

    async def store(self, key: str, value: Mapping[str, Any]) -> None:
        return None

    async def retrieve(self, key: str) -> Mapping[str, Any] | None:
        return None

    async def search(self, query: str, *, top_k: int = 10) -> Sequence[Mapping[str, Any]]:
        _log_invocation("store_search")
        return [{"text": "pirn replays"}, {"text": "declare your resources"}][:top_k]

    async def forget(self, key: str) -> None:
        return None

    async def close(self) -> None:
        return None


class ScriptedLLM(LLMProvider):
    """A provider answering every chat with one fixed sentence."""

    async def chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> Mapping[str, Any]:
        _log_invocation("llm_chat")
        return {"role": "assistant", "content": "the recorded answer"}

    def stream_chat(
        self,
        messages: Sequence[Mapping[str, Any]],
        *,
        model: str | None = None,
        max_tokens: int | None = None,
        temperature: float | None = None,
    ) -> AsyncIterator[StreamDelta]:
        raise NotImplementedError("not streamed in this worker")

    async def close(self) -> None:
        return None


class FixtureSearch(SearchBackend):
    """A search backend returning one fixed hit."""

    async def search(self, query: str, *, max_results: int) -> Sequence[Mapping[str, Any]]:
        _log_invocation("web_search")
        return [{"title": "pirn", "url": "https://pirn.example/", "snippet": query}]


class EchoBackend(SandboxBackend):
    """A sandbox backend echoing its stdin instead of running anything."""

    async def run(
        self,
        *,
        command: Sequence[str],
        stdin: str | None,
        timeout: float,
        max_output_bytes: int,
    ) -> SandboxResult:
        _log_invocation("sandbox_run")
        return SandboxResult(
            stdout=stdin or "", stderr="", exit_code=0, timed_out=False, truncated=False
        )


class AskAgent(StubAgent):
    """An agent that asks its ``llm`` and replies with the answer."""

    async def process(
        self,
        topic: str = "",
        llm: Any = None,
        reply: str = "ok",
        fail: bool = False,
        usage: Any = None,
        **_: Any,
    ) -> Any:
        response = await llm.chat([{"role": "user", "content": topic}])
        return await super().process(topic=str(response["content"]), reply=reply)


class ReplayWorker:
    """Build, record and replay one scenario per call."""

    def __init__(self, *, mode: str, workdir: Path) -> None:
        self._mode = mode
        self._workdir = workdir

    def _declare(self, resource: DeclarableResource, scenario: str, name: str) -> Any:
        """Declare ``resource`` as ``name@<version>`` unless the scenario is undeclared."""
        kind = scenario.rsplit("_", 1)[-1]
        if kind == "undeclared":
            return resource
        version = "v4" if kind == "redeclared" and self._mode == "replay" else "v3"
        return resource.declare_identity(f"{name}@{version}")

    @staticmethod
    def _connection() -> sqlite3.Connection:
        connection = sqlite3.connect(":memory:", check_same_thread=False)
        connection.execute("CREATE TABLE items (name TEXT)")
        connection.executemany("INSERT INTO items VALUES (?)", [("a",), ("b",)])
        return connection

    async def build(self, scenario: str) -> Tapestry:
        """Return the tapestry for ``scenario`` over a SQLite history and disk store."""
        scenario_dir = self._workdir / scenario
        scenario_dir.mkdir(parents=True, exist_ok=True)
        tapestry = Tapestry(
            history=SQLiteHistory(path=str(scenario_dir / "h.db")),
            data_store=LocalDiskDataStore(scenario_dir / "values", allow_unsigned=True),
        )
        family = scenario.split("_", 1)[0]
        tool: Any
        call: ToolCall
        if family == "sql":
            connector = self._declare(
                LoggedSqlite(connection=self._connection()), scenario, "prod-db"
            )
            tool = SqlQueryTool.bind(connector=connector)
            call = ToolCall(
                tool_name="sql_query",
                arguments={"query": "SELECT name FROM items ORDER BY name"},
                call_id="c1",
            )
        elif family == "retriever":
            tool = RetrieverTool.bind(store=self._declare(FixtureStore(), scenario, "kb/handbook"))
            call = ToolCall(tool_name="retriever", arguments={"query": "replay"}, call_id="c1")
        elif family == "rag":
            # The store is always declared; the scenario decides the provider.
            store = FixtureStore().declare_identity("kb/handbook@v3")
            tool = RagTool.bind(
                store=store, llm=self._declare(ScriptedLLM(), scenario, "llm/scripted")
            )
            call = ToolCall(tool_name="rag", arguments={"question": "what?"}, call_id="c1")
        elif family == "mcp":
            client = self._declare(McpClient(LoggedMcpTransport()), scenario, "mcp/stub-server")
            await client.open()
            tool = McpTool(
                client=client,
                name="echo",
                parameters_schema={"type": "object", "properties": {"text": {"type": "string"}}},
            )
            call = ToolCall(tool_name="echo", arguments={"text": "hello"}, call_id="c1")
        elif family == "agent":
            llm = self._declare(ScriptedLLM(), scenario, "llm/scripted")
            with Tapestry():
                agent = AskAgent(reply="agent", llm=llm, _config=KnotConfig(id="asker"))
            tool = AgentTool(agent, name="asker")
            call = ToolCall(tool_name="asker", arguments={"topic": "why?"}, call_id="c1")
        elif family == "search":
            tool = WebSearchTool.bind(
                backend=self._declare(FixtureSearch(), scenario, "search/fixture")
            )
            call = ToolCall(tool_name="web_search", arguments={"query": "pirn"}, call_id="c1")
        elif family == "sandbox":
            executor = SandboxExecutor(enabled=True, backend=EchoBackend())
            tool = PythonExecTool.bind(executor=self._declare(executor, scenario, "sandbox/echo"))
            call = ToolCall(tool_name="python_exec", arguments={"code": "print(1)"}, call_id="c1")
        else:
            raise SystemExit(f"unknown scenario {scenario!r}")
        with tapestry:
            ToolInvocation(tool=tool, call=call, _config=KnotConfig(id="invoke"))
        return tapestry

    async def run(self, scenario: str) -> dict[str, Any]:
        """Record or replay ``scenario`` and return a JSON-friendly summary."""
        tapestry = await self.build(scenario)
        run_id_file = self._workdir / scenario / "run_id"
        if self._mode == "record":
            result = await tapestry.run(RunRequest())
            run_id_file.write_text(result.run_id)
            return {"outcome": "RECORDED", "output": self._describe(result.outputs["invoke"])}
        session = await ReplaySession.from_history(
            history=tapestry.history, run_id=run_id_file.read_text()
        )
        try:
            result = await tapestry.run(RunRequest(), replay=session)
        except ReplayError as exc:
            return {"outcome": "REFUSED", "error": type(exc).__name__}
        return {"outcome": "SERVED", "output": self._describe(result.outputs["invoke"])}

    @staticmethod
    def _describe(output: Any) -> Any:
        """Reduce a tool result view to its status and a JSON-friendly value."""
        value = output.result
        if hasattr(value, "data"):
            value = value.data
        return {"status": str(output.status), "result": json.loads(json.dumps(value, default=str))}


async def main(argv: list[str]) -> None:
    """Entry point: ``<mode> <workdir> <scenario>...``."""
    mode, workdir, *scenarios = argv
    worker = ReplayWorker(mode=mode, workdir=Path(workdir))
    summary = {scenario: await worker.run(scenario) for scenario in scenarios}
    print(json.dumps(summary))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1:]))
