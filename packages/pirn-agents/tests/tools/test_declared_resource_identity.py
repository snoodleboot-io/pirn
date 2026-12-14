"""Operator-declared identity for the live resources tools are bound to (PIR-851).

A tool bound to a live resource — a SQL connector, a memory store, a search
backend, an MCP client, a sandbox, an LLM provider, or an agent holding any of
them — hashes by that resource's per-instance token, so its recorded calls never
replay in another process. ``resource.declare_identity("prod-db@v3")`` replaces the
token with the operator's claim. These tests pin, for every resource base and every
resource-backed tool:

* undeclared stays identity-keyed: two equally configured resources hash apart;
* the same declared identity hashes equal on two separate instances;
* two different declared identities never hash equal;
* the declared form carries the class and the string, nothing else, and a
  credential cannot be declared.

The two-interpreter proof lives in ``test_cross_process_declared_identity_replay.py``.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from typing import Any

import pytest
from pirn.connectors.http_connector import HttpConnector
from pirn.core.content_hasher import ContentHasher
from pirn.core.declarable_resource import DeclarableResource
from pirn.core.knot_config import KnotConfig
from pirn.exceptions.pirn_config_error import PirnConfigError
from pirn.security.credential_ref import CredentialRef
from pirn.tapestry import Tapestry

from pirn_agents.connectors.http_search_connector import HttpSearchConnector
from pirn_agents.connectors.sql_service_connector import SqlServiceConnector
from pirn_agents.llm.openai_compatible_provider import OpenAICompatibleProvider
from pirn_agents.mcp.mcp_client import McpClient
from pirn_agents.mcp.mcp_connector import McpConnector
from pirn_agents.mcp.mcp_tool import McpTool
from pirn_agents.performance.run_budget import RunBudget
from pirn_agents.retrieval.vector_stores.vector_memory_store import VectorMemoryStore
from pirn_agents.tools.agent_tool import AgentTool
from pirn_agents.tools.retrieval.rag_tool import RagTool
from pirn_agents.tools.retrieval.retriever_tool import RetrieverTool
from pirn_agents.tools.sandbox.python_exec_tool import PythonExecTool
from pirn_agents.tools.sandbox.sandbox_executor import SandboxExecutor
from pirn_agents.tools.sandbox.shell_tool import ShellTool
from pirn_agents.tools.sql.aiosqlite_connector import AiosqliteConnector
from pirn_agents.tools.sql.sql_query_tool import SqlQueryTool
from pirn_agents.tools.sql.sqlite_connector import SqliteConnector
from pirn_agents.tools.web.web_search_tool import WebSearchTool
from tests.agent_tool_doubles import StubAgent
from tests.conftest import StubLLMProvider, StubMemoryStore
from tests.mcp.stub_mcp import StubMcpTransport

SENTINEL = "sk-PIR851-SENTINEL-SECRET"

#: One builder per resource kind, each returning a fresh, equally configured instance.
RESOURCES: dict[str, Callable[[], DeclarableResource]] = {
    "SqliteConnector": lambda: SqliteConnector(
        connection=sqlite3.connect(":memory:", check_same_thread=False)
    ),
    "AiosqliteConnector": lambda: AiosqliteConnector(database=":memory:"),
    "SqlServiceConnector": lambda: SqlServiceConnector(driver="aiosqlite", database=":memory:"),
    "StubMemoryStore": StubMemoryStore,
    "VectorMemoryStore": VectorMemoryStore,
    "HttpSearchConnector": lambda: HttpSearchConnector(
        http=HttpConnector(base_url="https://search.example"), endpoint="/search"
    ),
    "McpClient": lambda: McpClient(StubMcpTransport()),
    "McpConnector": lambda: McpConnector(transport_factory=StubMcpTransport),
    "SandboxExecutor": lambda: SandboxExecutor(enabled=True),
    "StubLLMProvider": lambda: StubLLMProvider(["answer"]),
    "OpenAICompatibleProvider": lambda: OpenAICompatibleProvider(
        model="m", base_url="https://api.example/v1", client=object()
    ),
}


def _agent_tool(llm: Any) -> AgentTool:
    """An ``AgentTool`` whose agent holds ``llm`` as a literal input."""
    with Tapestry():
        agent = StubAgent(reply="ok", llm=llm, _config=KnotConfig(id="agent"))
    return AgentTool(agent)


#: Each resource-backed tool: how to make its resource(s), and how to bind them.
TOOLS: dict[str, tuple[Callable[[], list[DeclarableResource]], Callable[..., Any]]] = {
    "SqlQueryTool": (
        lambda: [RESOURCES["SqliteConnector"]()],
        lambda connector: SqlQueryTool.bind(connector=connector),
    ),
    "RetrieverTool": (
        lambda: [StubMemoryStore()],
        lambda store: RetrieverTool.bind(store=store),
    ),
    "RagTool": (
        lambda: [StubMemoryStore(), StubLLMProvider(["answer"])],
        lambda store, llm: RagTool.bind(store=store, llm=llm),
    ),
    "WebSearchTool": (
        lambda: [RESOURCES["HttpSearchConnector"]()],
        lambda backend: WebSearchTool.bind(backend=backend),
    ),
    "PythonExecTool": (
        lambda: [SandboxExecutor(enabled=True)],
        lambda executor: PythonExecTool.bind(executor=executor),
    ),
    "ShellTool": (
        lambda: [SandboxExecutor(enabled=True)],
        lambda executor: ShellTool.bind(executor=executor),
    ),
    "McpTool": (
        lambda: [McpClient(StubMcpTransport())],
        lambda client: McpTool(client=client, name="echo"),
    ),
    "AgentTool": (
        lambda: [StubLLMProvider(["answer"])],
        _agent_tool,
    ),
}


def _declared(resources: list[DeclarableResource], suffix: str) -> list[DeclarableResource]:
    """Declare each resource as ``resource-<index>@<suffix>``."""
    return [
        resource.declare_identity(f"resource-{index}@{suffix}")
        for index, resource in enumerate(resources)
    ]


# ---------------------------------------------------------------------------- resources


@pytest.mark.parametrize("kind", sorted(RESOURCES))
def test_an_undeclared_resource_hashes_by_instance(kind: str) -> None:
    # Arrange — two separate resources with identical configuration.
    first, second = RESOURCES[kind](), RESOURCES[kind]()

    # Act
    canonical = first.__pirn_canonical__()

    # Assert — the per-instance token: replay in another process refuses.
    assert first.declared_identity is None
    assert isinstance(canonical, str)
    assert canonical.startswith(f"<{type(first).__name__}@")
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


@pytest.mark.parametrize("kind", sorted(RESOURCES))
def test_the_same_declared_identity_hashes_equal_on_separate_instances(kind: str) -> None:
    # Arrange
    first = RESOURCES[kind]().declare_identity("prod@v3")
    second = RESOURCES[kind]().declare_identity("prod@v3")

    # Act / Assert
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


@pytest.mark.parametrize("kind", sorted(RESOURCES))
def test_different_declared_identities_never_hash_equal(kind: str) -> None:
    # Arrange
    first = RESOURCES[kind]().declare_identity("prod@v3")
    second = RESOURCES[kind]().declare_identity("prod@v4")

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


@pytest.mark.parametrize("kind", sorted(RESOURCES))
def test_the_declared_form_is_the_class_and_the_string_only(kind: str) -> None:
    # Arrange
    resource = RESOURCES[kind]()

    # Act
    returned = resource.declare_identity("prod@v3")

    # Assert
    resource_type = type(resource)
    assert returned is resource
    assert resource.declared_identity == "prod@v3"
    assert resource.__pirn_canonical__() == {
        "__pirn_type__": "declared_resource",
        "resource": f"{resource_type.__module__}.{resource_type.__qualname__}",
        "identity": "prod@v3",
    }


def test_two_resource_classes_declaring_one_identity_do_not_match() -> None:
    # Arrange — a store and a provider both named "shared@v1".
    store = StubMemoryStore().declare_identity("shared@v1")
    provider = StubLLMProvider(["x"]).declare_identity("shared@v1")

    # Act / Assert
    assert ContentHasher.hash(store) != ContentHasher.hash(provider)


def test_the_operator_owns_the_claim_different_data_under_one_identity_matches() -> None:
    # Arrange — two databases holding different rows, declared as one. pirn cannot
    # see the difference; the declaration is the operator's statement that there is
    # none. This pins the documented contract, not a safety property.
    with_rows = sqlite3.connect(":memory:", check_same_thread=False)
    with_rows.execute("CREATE TABLE t (x INTEGER)")
    empty = sqlite3.connect(":memory:", check_same_thread=False)
    first = SqliteConnector(connection=with_rows).declare_identity("prod-db@v3")
    second = SqliteConnector(connection=empty).declare_identity("prod-db@v3")

    # Act / Assert
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


# ---------------------------------------------------------------------- LLM providers


def test_a_declared_identity_replaces_an_http_providers_content_identity() -> None:
    # Arrange — content-identified providers that differ by model.
    model_a = OpenAICompatibleProvider(model="m-a", base_url="https://api.example/v1")
    model_b = OpenAICompatibleProvider(model="m-b", base_url="https://api.example/v1")
    assert ContentHasher.hash(model_a) != ContentHasher.hash(model_b)

    # Act — the operator declares both to be the same deployment.
    model_a.declare_identity("chat-deployment@v1")
    model_b.declare_identity("chat-deployment@v1")

    # Assert — the declaration wins, and the model no longer appears.
    assert ContentHasher.hash(model_a) == ContentHasher.hash(model_b)
    assert "m-a" not in json.dumps(model_a.__pirn_canonical__())


def test_a_provider_refuses_an_identity_containing_its_api_key() -> None:
    # Arrange
    provider = OpenAICompatibleProvider(
        model="m", base_url="https://api.example/v1", credential=CredentialRef(secret=SENTINEL)
    )

    # Act / Assert
    with pytest.raises(PirnConfigError, match="credential"):
        provider.declare_identity(f"openai/{SENTINEL}")
    assert provider.declared_identity is None


def test_a_provider_declared_identity_holds_no_credential_or_endpoint() -> None:
    # Arrange
    provider = OpenAICompatibleProvider(
        model="m",
        base_url="https://api.example/v1",
        credential=CredentialRef(secret=SENTINEL),
    ).declare_identity("chat@v1")

    # Act
    canonical = json.dumps(provider.__pirn_canonical__())

    # Assert
    assert SENTINEL not in canonical
    assert "api.example" not in canonical


# --------------------------------------------------------------------- credentials


def test_a_sql_service_connector_refuses_an_identity_containing_its_credential() -> None:
    # Arrange
    connector = SqlServiceConnector(
        driver="aiosqlite", database=":memory:", credential=CredentialRef(secret=SENTINEL)
    )

    # Act / Assert
    with pytest.raises(PirnConfigError, match="credential"):
        connector.declare_identity(f"db-{SENTINEL}")


def test_a_search_connector_refuses_its_http_credential_and_its_query_key() -> None:
    # Arrange — a search API key commonly travels as an extra query parameter.
    backend = HttpSearchConnector(
        http=HttpConnector(base_url="https://s.example", credential=CredentialRef(secret=SENTINEL)),
        endpoint="/search",
        extra_params={"key": "QUERY-KEY-0123456789"},
    )

    # Act / Assert
    with pytest.raises(PirnConfigError, match="credential"):
        backend.declare_identity(f"search-{SENTINEL}")
    with pytest.raises(PirnConfigError, match="credential"):
        backend.declare_identity("search-QUERY-KEY-0123456789")
    assert backend.declare_identity("web-search@v1").declared_identity == "web-search@v1"


@pytest.mark.parametrize(
    "identity",
    ["postgresql://app:hunter2@db/prod", "postgresql://app@db/prod", "app:hunter2@db"],
)
def test_a_dsn_with_userinfo_cannot_be_declared(identity: str) -> None:
    # Arrange
    connector = SqlServiceConnector(driver="aiosqlite", database=":memory:")

    # Act / Assert
    with pytest.raises(PirnConfigError, match="userinfo"):
        connector.declare_identity(identity)


# --------------------------------------------------------------------------- tools


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_tool_bound_to_undeclared_resources_hashes_by_instance(tool: str) -> None:
    # Arrange
    make_resources, bind = TOOLS[tool]

    # Act
    first, second = bind(*make_resources()), bind(*make_resources())

    # Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_tool_bound_to_resources_declaring_one_identity_hashes_equal(tool: str) -> None:
    # Arrange — separate resource instances, each declared the same.
    make_resources, bind = TOOLS[tool]

    # Act
    first = bind(*_declared(make_resources(), "v1"))
    second = bind(*_declared(make_resources(), "v1"))

    # Assert
    assert isinstance(first.__pirn_canonical__(), dict)
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


@pytest.mark.parametrize("tool", sorted(TOOLS))
def test_a_tool_bound_to_resources_declaring_another_identity_differs(tool: str) -> None:
    # Arrange
    make_resources, bind = TOOLS[tool]

    # Act
    first = bind(*_declared(make_resources(), "v1"))
    second = bind(*_declared(make_resources(), "v2"))

    # Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_a_rag_tool_with_only_its_store_declared_still_hashes_by_instance() -> None:
    # Arrange — every resource must be declared; the provider here is not.
    def build() -> Any:
        store = StubMemoryStore().declare_identity("kb/handbook@v1")
        return RagTool.bind(store=store, llm=StubLLMProvider(["answer"]))

    # Act / Assert
    assert ContentHasher.hash(build()) != ContentHasher.hash(build())


def test_an_mcp_tool_whose_client_was_cleared_is_identity_keyed() -> None:
    # Arrange
    tool = McpTool(client=McpClient(StubMcpTransport()).declare_identity("mcp/a@v1"), name="echo")

    # Act
    tool._clear_credentials()

    # Assert
    assert isinstance(tool.__pirn_canonical__(), str)


def test_an_mcp_tool_names_the_remote_tool() -> None:
    # Arrange — one declared client, one name, two remote tools.
    client = McpClient(StubMcpTransport()).declare_identity("mcp/a@v1")
    renamed_echo = McpTool(client=client, name="echo").named("lookup")
    renamed_add = McpTool(client=client, name="add").named("lookup")

    # Act / Assert — the declaration matches; the remote tool still separates them.
    assert renamed_echo.declaration() == renamed_add.declaration()
    assert ContentHasher.hash(renamed_echo) != ContentHasher.hash(renamed_add)


def test_an_agent_tool_names_the_agents_knot_id_and_literal_inputs() -> None:
    # Arrange
    llm = StubLLMProvider(["answer"]).declare_identity("llm/a@v1")
    with Tapestry():
        baseline = StubAgent(reply="ok", llm=llm, _config=KnotConfig(id="agent"))
        other_id = StubAgent(reply="ok", llm=llm, _config=KnotConfig(id="other"))
    with Tapestry():
        other_reply = StubAgent(reply="no", llm=llm, _config=KnotConfig(id="agent"))

    # Act
    reference = ContentHasher.hash(AgentTool(baseline))

    # Assert
    assert ContentHasher.hash(AgentTool(baseline)) == reference
    assert ContentHasher.hash(AgentTool(other_id)) != reference
    assert ContentHasher.hash(AgentTool(other_reply)) != reference


def test_an_agent_tool_over_a_factory_built_agent_class_is_identity_keyed() -> None:
    # Arrange — a ``<locals>`` class has no process-independent name.
    class LocalAgent(StubAgent):
        pass

    with Tapestry():
        agent = LocalAgent(reply="ok", _config=KnotConfig(id="agent"))

    # Act / Assert
    assert isinstance(AgentTool(agent).__pirn_canonical__(), str)


def test_an_agent_tool_with_a_budget_subclass_is_identity_keyed() -> None:
    # Arrange — a subclass may enforce more than its fields say.
    class StricterBudget(RunBudget):
        pass

    with Tapestry():
        agent = StubAgent(reply="ok", _config=KnotConfig(id="agent"))

    # Act
    plain = AgentTool(agent, budget=RunBudget(max_iterations=3))
    stricter = AgentTool(agent, budget=StricterBudget(max_iterations=3))

    # Assert
    assert isinstance(plain.__pirn_canonical__(), dict)
    assert isinstance(stricter.__pirn_canonical__(), str)
