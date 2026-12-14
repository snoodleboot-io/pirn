"""Gate: every content-identified tool capability hashes every input that changes it.

A capability's content hash decides whether a recorded call replays (PIR-840). Since
tools became knots, a capability is a :class:`ToolFactory` over a ``Tool`` class plus
its bound inputs, and its hash covers the class's process-independent name, the
declaration and every bound input. Two hooks can narrow that, and this gate exists for
them: a ``Tool`` class may normalise its bound inputs through
:meth:`Tool.content_identity`, and a ``ToolFactory`` subclass declares its content form
in ``_content_form``. A hook that forgets an input hashes two differently-behaving
capabilities equal, and replay serves one's recording to the other; the measured case
was ``ReadFileTool`` bound to root A served as root B.

Checks:

* **Per-input variation.** For each case, build a baseline, confirm it is
  content-identified and hashes equal when rebuilt (otherwise "the hash changed" would
  be vacuous), then vary each input one at a time and assert the hash changes. The
  inputs covered must equal the introspected signature (``process()`` for a tool
  class, the constructor or decorator for a factory), so a new input fails here until
  someone decides what it does to identity.
* **Coverage ratchet.** Every class in the workspace (``packages/``, ``examples/``,
  ``scripts/``) that defines either hook must have a case or a named exemption, by
  exact equality. The scan is whole-workspace and by AST, not by importing one
  package, because a package-local registry previously missed classes defined
  elsewhere. Classes outside the tool hierarchy that use the ``content_identity``
  name (the HTTP LLM providers) are gated by
  ``tests/llm/test_llm_provider_identity_gate.py``.
* **Inheritance ratchet.** ``_content_form`` is honoured only on the class that
  defines it, so a ``ToolFactory`` subclass that carries config of its own stays
  identity-keyed until it declares that config. Every such subclass in the workspace
  must be listed as intentionally identity-keyed, so a subclass whose author
  *expected* replay is surfaced rather than silently refusing.
"""

from __future__ import annotations

import ast
import contextlib
import importlib
import inspect
import pkgutil
import re
import tempfile
import unittest
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, ClassVar

from pirn.core.content_hasher import ContentHasher
from pirn.core.knot_config import KnotConfig
from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.tapestry import Tapestry
from pydantic import BaseModel

from pirn_agents.mcp.mcp_client import McpClient
from pirn_agents.mcp.mcp_tool import McpTool
from pirn_agents.performance.run_budget import RunBudget
from pirn_agents.specializations.structured_output.extraction_tool import ExtractionTool
from pirn_agents.tools.agent_tool import AgentTool
from pirn_agents.tools.calculator.calculator_tool import CalculatorTool
from pirn_agents.tools.definition_reference import DefinitionReference
from pirn_agents.tools.filesystem.glob_tool import GlobTool
from pirn_agents.tools.filesystem.list_dir_tool import ListDirTool
from pirn_agents.tools.filesystem.read_file_tool import ReadFileTool
from pirn_agents.tools.filesystem.write_file_tool import WriteFileTool
from pirn_agents.tools.tool import Tool
from pirn_agents.tools.tool_decorator import ToolDecorator
from pirn_agents.tools.tool_factory import ToolFactory
from pirn_agents.tools.web.html_to_text_tool import HtmlToTextTool
from pirn_agents.tools.web.http_request_tool import HttpRequestTool
from tests.agent_tool_doubles import StubAgent
from tests.conftest import StubLLMProvider
from tests.mcp.stub_mcp import StubMcpTransport

#: Classes that define a hook without being production opt-ins, as
#: ``<workspace-relative path>::<class name>``. ``Tool`` and ``ToolFactory`` declare
#: the defaults; the test double exists to exercise the key-preservation rule.
EXEMPT = frozenset(
    {
        "packages/pirn-agents/pirn_agents/tools/tool.py::Tool",
        "packages/pirn-agents/pirn_agents/tools/tool_factory.py::ToolFactory",
        "packages/pirn-agents/tests/tools/test_tool_content_identity.py::KeyDroppingTool",
    }
)

#: ``ToolFactory`` subclasses that do not declare ``_content_form`` and are therefore
#: identity-keyed on purpose: each carries config the base content form cannot see.
IDENTITY_KEYED_FACTORIES = frozenset(
    {
        # A configurable result, handler or stream, and its recorded calls.
        "packages/pirn-agents/pirn_agents/testing/stub_tool.py::StubTool",
        # The review reproductions: constant audit form and identity token, and a
        # subclass whose own config the base content form would not see.
        "packages/pirn-agents/tests/tools/test_tool_content_identity.py::AuditCollapsingFactory",
        "packages/pirn-agents/tests/tools/test_tool_content_identity.py::PrefixedEchoFactory",
    }
)

#: Directory names never scanned: virtualenvs, caches, and git worktrees.
SKIPPED_DIRECTORIES = frozenset(
    {".venv", "venv", "__pycache__", "node_modules", ".git", "build", "dist", ".claude"}
)

#: The hooks a class can define, by the root of the hierarchy that honours them.
HOOKS = {"Tool": "content_identity", "ToolFactory": "_content_form"}


class GateState:
    """Canonical injected state for the ``@ToolDecorator.decorate`` ``state`` variation."""

    def __init__(self, tenant: str) -> None:
        self.tenant = tenant

    def __pirn_canonical__(self) -> dict[str, str]:
        """Declare the tenant as this state's whole identity."""
        return {"tenant": self.tenant}


class GateArguments(BaseModel):
    a: int


def gate_add(a: int, state: Any = None) -> int:
    """Baseline function."""
    return a


def gate_negate(a: int, state: Any = None) -> int:
    """Alternate function."""
    return -a


class Case:
    """One gate case: how to build the capability, its baseline and one variant per input."""

    def __init__(
        self,
        build: Callable[[Mapping[str, Any]], Any],
        signature: set[str],
        baseline: Mapping[str, Any],
        variants: Mapping[str, Any],
    ) -> None:
        self.build = build
        self.signature = signature
        self.baseline = baseline
        self.variants = variants


class TestContentIdentifiedCapabilitiesHashEveryInput(unittest.TestCase):
    def setUp(self) -> None:
        self._root_a = tempfile.TemporaryDirectory()
        self._root_b = tempfile.TemporaryDirectory()

    def tearDown(self) -> None:
        self._root_a.cleanup()
        self._root_b.cleanup()

    def cases(self) -> dict[type, Case]:
        """Return the gate case for each class that defines a hook, plus the base tools."""
        root_a, root_b = self._root_a.name, self._root_b.name
        cases: dict[type, Case] = {
            CalculatorTool: self._tool_case(
                CalculatorTool, {"expression": "1"}, {"expression": "2"}
            ),
            HtmlToTextTool: self._tool_case(
                HtmlToTextTool, {"html": "<p/>", "max_chars": 10}, {"html": "<b/>", "max_chars": 11}
            ),
            HttpRequestTool: self._tool_case(
                HttpRequestTool,
                {
                    "url": "https://a.example/",
                    "method": "GET",
                    "max_bytes": 10,
                    "timeout": 1.0,
                    "connect_timeout": 1.0,
                    "client": None,
                    "resolver": None,
                },
                # An injected client or resolver has no content form, so binding one
                # makes the capability identity-keyed — which also changes the hash.
                # The host allowlist and private-address policy are ClassVars
                # (PIR-817): the class reference covers them.
                {
                    "url": "https://b.example/",
                    "method": "HEAD",
                    "max_bytes": 11,
                    "timeout": 2.0,
                    "connect_timeout": 2.0,
                    "client": object(),
                    "resolver": object(),
                },
            ),
            ExtractionTool: Case(
                build=lambda kwargs: ExtractionTool(**kwargs),
                signature=self._parameters(ExtractionTool.__init__),
                baseline={"name": "extract", "description": "d", "parameters_schema": {}},
                variants={
                    "name": "other",
                    "description": "other",
                    "parameters_schema": {"type": "object"},
                },
            ),
            ToolDecorator: Case(
                build=lambda kwargs: self._decorate(**kwargs),
                signature=self._parameters(ToolDecorator.decorate) - {"fn"} | {"function"},
                baseline={"function": gate_add},
                variants={
                    "function": gate_negate,
                    "name": "other",
                    "description": "other",
                    "args_model": GateArguments,
                    "arg_docs": {"a": "the number"},
                    "examples": {"a": 3},
                    "scope": "math",
                    "mutating": True,
                    "approval_required": True,
                    "cost_hint": 1.0,
                    "state": GateState("prod"),
                },
            ),
        }
        filesystem: tuple[tuple[type[Tool], dict[str, Any], dict[str, Any]], ...] = (
            (
                ReadFileTool,
                {"path": "a", "root": root_a, "max_bytes": 10},
                {"path": "b", "root": root_b, "max_bytes": 11},
            ),
            (
                WriteFileTool,
                {"path": "a", "content": "x", "root": root_a, "max_bytes": 10},
                {"path": "b", "content": "y", "root": root_b, "max_bytes": 11},
            ),
            (
                ListDirTool,
                {"path": "a", "root": root_a, "max_entries": 10},
                {"path": "b", "root": root_b, "max_entries": 11},
            ),
            (
                GlobTool,
                {"pattern": "*.py", "root": root_a, "max_results": 10},
                {"pattern": "*.md", "root": root_b, "max_results": 11},
            ),
        )
        for tool_type, baseline, variants in filesystem:
            cases[tool_type] = self._tool_case(tool_type, baseline, variants)
        cases[McpTool] = Case(
            build=lambda kwargs: McpTool(**kwargs),
            signature=self._parameters(McpTool.__init__),
            # Each client declares its server (PIR-851); undeclared, the client's
            # per-instance token would make every rebuild differ.
            baseline={
                "client": self._mcp_client("mcp/tracker@v1"),
                "name": "echo",
                "description": "",
                "parameters_schema": None,
            },
            variants={
                "client": self._mcp_client("mcp/tracker@v2"),
                "name": "add",
                "description": "other",
                "parameters_schema": {"type": "object", "properties": {"a": {"type": "integer"}}},
            },
        )
        cases[AgentTool] = Case(
            build=lambda kwargs: AgentTool(**kwargs),
            signature=self._parameters(AgentTool.__init__),
            baseline={
                "agent": self._agent("agent", reply="ok", llm="llm/a@v1"),
                "name": None,
                "description": None,
                "input_schema": None,
                "provider": None,
                "budget": None,
                "max_depth": 8,
            },
            # One variant per agent facet the form names: its literal inputs (the
            # declared llm included), its knot id; then the tool's own policy.
            variants={
                "agent": self._agent("agent", reply="ok", llm="llm/a@v2"),
                "name": "other",
                "description": "other",
                "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
                "provider": StubLLMProvider(["x"]).declare_identity("llm/pooled@v1"),
                "budget": RunBudget(max_iterations=3),
                "max_depth": 3,
            },
        )
        return cases

    @staticmethod
    def _mcp_client(identity: str) -> McpClient:
        """An MCP client over an in-memory server, declared as ``identity``."""
        return McpClient(StubMcpTransport()).declare_identity(identity)

    @staticmethod
    def _agent(knot_id: str, *, reply: str, llm: str) -> StubAgent:
        """A stub agent whose ``llm`` is a provider declared as ``llm``."""
        provider = StubLLMProvider([reply]).declare_identity(llm)
        with Tapestry():
            return StubAgent(reply=reply, llm=provider, _config=KnotConfig(id=knot_id))

    @staticmethod
    def _tool_case(
        tool_type: type[Tool], baseline: Mapping[str, Any], variants: Mapping[str, Any]
    ) -> Case:
        """A case binding every ``process()`` input of ``tool_type``."""
        return Case(
            build=lambda kwargs: tool_type.bind(**kwargs),
            signature=TestContentIdentifiedCapabilitiesHashEveryInput._parameters(
                tool_type.process
            ),
            baseline=baseline,
            variants=variants,
        )

    @staticmethod
    def _decorate(function: Callable[..., Any], **options: Any) -> Any:
        """Decorate ``function`` as a tool, bare or with ``options``."""
        if options:
            return ToolDecorator.decorate(**options)(function)
        return ToolDecorator.decorate(function)

    @staticmethod
    def _parameters(target: Callable[..., Any]) -> set[str]:
        """Named parameters of ``target``, without ``self``/``cls`` and ``*``/``**`` catch-alls."""
        return {
            name
            for name, parameter in inspect.signature(target).parameters.items()
            if name not in ("self", "cls")
            and parameter.kind not in (parameter.VAR_KEYWORD, parameter.VAR_POSITIONAL)
        }

    @staticmethod
    def _is_content(capability: Any) -> bool:
        return isinstance(capability.__pirn_canonical__(), dict)

    def test_each_case_covers_exactly_the_introspected_signature(self) -> None:
        for owner, case in self.cases().items():
            with self.subTest(owner=owner.__name__):
                assert set(case.variants) == case.signature

    def test_each_baseline_is_content_identified_and_stable(self) -> None:
        for owner, case in self.cases().items():
            with self.subTest(owner=owner.__name__):
                first, second = case.build(case.baseline), case.build(case.baseline)

                assert self._is_content(first)
                assert ContentHasher.hash(first) == ContentHasher.hash(second)

    def test_varying_any_input_changes_the_hash(self) -> None:
        for owner, case in self.cases().items():
            reference = ContentHasher.hash(case.build(case.baseline))
            for name, value in case.variants.items():
                with self.subTest(owner=owner.__name__, input=name):
                    varied = case.build({**case.baseline, name: value})

                    assert ContentHasher.hash(varied) != reference

    def test_every_class_defining_a_hook_in_the_workspace_has_a_case(self) -> None:
        declaring, _ = self._scan(self._workspace_root())
        cased = self._cased_types()
        covered = {
            finding
            for finding in declaring
            if any(self._is_case_for(finding, owner) for owner in cased)
        }

        assert declaring == covered | EXEMPT, (
            "a class defines a content-identity hook without a gate case (or an exemption "
            f"names a class that no longer defines one): {sorted(declaring ^ (covered | EXEMPT))}"
        )

    def test_every_factory_subclass_without_a_content_form_is_intentionally_identity_keyed(
        self,
    ) -> None:
        _, identity_keyed = self._scan(self._workspace_root())

        assert identity_keyed == IDENTITY_KEYED_FACTORIES, (
            "a ToolFactory subclass does not declare _content_form, so it is identity-keyed; "
            "declare it with the subclass's config, or list it here: "
            f"{sorted(identity_keyed ^ IDENTITY_KEYED_FACTORIES)}"
        )

    def test_every_loaded_class_defining_a_hook_has_a_case(self) -> None:
        """Runtime twin of the AST scan: catches hooks reached by dynamic bases."""
        cased = self._cased_types()
        uncovered = [
            f"{owner.__module__}.{owner.__qualname__}"
            for root, hook in ((Tool, "content_identity"), (ToolFactory, "_content_form"))
            for owner in self._all_subclasses(root)
            if hook in vars(owner)
            and owner not in cased
            and not any(self._is_case_for(entry, owner) for entry in EXEMPT)
        ]

        assert uncovered == []

    def _cased_types(self) -> set[type]:
        """The classes the cases cover; the decorator's case covers the class it produces."""
        cased = {owner for owner in self.cases() if owner is not ToolDecorator}
        cased.add(type(ToolDecorator.decorate(gate_add)))
        return cased

    @staticmethod
    def _is_case_for(finding: str, owner: type) -> bool:
        path, name = finding.rsplit("::", 1)
        module_path = owner.__module__.replace(".", "/") + ".py"
        return name == owner.__name__ and path.endswith(module_path)

    @staticmethod
    def _all_subclasses(root: type) -> set[type]:
        found: set[type] = set()
        pending = [root]
        while pending:
            for subclass in pending.pop().__subclasses__():
                if subclass not in found:
                    found.add(subclass)
                    pending.append(subclass)
        return found

    @staticmethod
    def _workspace_root() -> Path:
        for candidate in Path(__file__).resolve().parents:
            if (candidate / "packages").is_dir() and (candidate / "examples").is_dir():
                return candidate
        raise AssertionError(
            "workspace root (a directory holding packages/ and examples/) not found above "
            f"{__file__}; the coverage scan must see the whole workspace"
        )

    @staticmethod
    def _scan(workspace: Path) -> tuple[set[str], set[str]]:
        """Return ``(classes defining a hook, factory subclasses without one)``.

        A ``content_identity`` definition counts only on a class that reaches ``Tool``,
        and a ``_content_form`` definition only on one that reaches ``ToolFactory``;
        inheritance is resolved by base-class *name*, which over-reports on a name
        collision — the safe direction for a gate.
        """
        sources: dict[str, str] = {}
        for top in ("packages", "examples", "scripts"):
            for source in sorted((workspace / top).rglob("*.py")):
                relative = source.relative_to(workspace)
                if not SKIPPED_DIRECTORIES.intersection(relative.parts):
                    sources[relative.as_posix()] = source.read_text(encoding="utf-8")
        ancestry = TestContentIdentifiedCapabilitiesHashEveryInput._ancestry(sources)
        declaring: set[str] = set()
        factories_without: set[str] = set()
        for path, text in sources.items():
            if not any(needle in text for needle in (*HOOKS.values(), "ToolFactory")):
                continue
            for node in ast.walk(ast.parse(text)):
                if not isinstance(node, ast.ClassDef):
                    continue
                entry = f"{path}::{node.name}"
                defined = TestContentIdentifiedCapabilitiesHashEveryInput._defined_methods(node)
                for root, hook in HOOKS.items():
                    if hook in defined and TestContentIdentifiedCapabilitiesHashEveryInput._reaches(
                        node, root, ancestry
                    ):
                        declaring.add(entry)
                is_factory = node.name != "ToolFactory" and (
                    TestContentIdentifiedCapabilitiesHashEveryInput._reaches(
                        node, "ToolFactory", ancestry
                    )
                )
                if is_factory and "_content_form" not in defined:
                    factories_without.add(entry)
        return declaring, factories_without

    @staticmethod
    def _reaches(node: ast.ClassDef, root: str, ancestry: Mapping[str, set[str]]) -> bool:
        """Whether ``node`` is ``root`` or reaches it through the bases *it* lists.

        Starting from the node's own bases, not its name, keeps two same-named classes
        (an example's ``StubTool(Tool)`` and the kit's ``StubTool(ToolFactory)``) apart.
        """
        if node.name == root:
            return True
        return any(
            TestContentIdentifiedCapabilitiesHashEveryInput._descends_from(base, root, ancestry)
            for base in TestContentIdentifiedCapabilitiesHashEveryInput._base_names(node)
        )

    @staticmethod
    def _base_names(node: ast.ClassDef) -> set[str]:
        return {
            base.id if isinstance(base, ast.Name) else base.attr
            for base in node.bases
            if isinstance(base, (ast.Name, ast.Attribute))
        }

    @staticmethod
    def _ancestry(sources: Mapping[str, str]) -> dict[str, set[str]]:
        """Index every class name in the workspace to the base-class names it lists.

        A regex over the source text rather than a parse of every file, to keep the
        scan fast. Same-named classes merge their bases, which can only widen what
        counts as a tool — the safe direction for a gate.
        """
        ancestry: dict[str, set[str]] = {}
        header = re.compile(r"^\s*class\s+(\w+)\s*\(([^)]*)\)", re.MULTILINE)
        for text in sources.values():
            for match in header.finditer(text):
                bases = {
                    base.split("[", 1)[0].strip().rsplit(".", 1)[-1]
                    for base in match.group(2).split(",")
                    if base.strip() and "=" not in base
                }
                ancestry.setdefault(match.group(1), set()).update(bases)
        return ancestry

    @staticmethod
    def _descends_from(name: str, root: str, ancestry: Mapping[str, set[str]]) -> bool:
        """Whether class ``name`` is ``root`` or reaches it through listed base names."""
        seen: set[str] = set()
        pending = [name]
        while pending:
            current = pending.pop()
            if current == root:
                return True
            if current not in seen:
                seen.add(current)
                pending.extend(ancestry.get(current, ()))
        return False

    @staticmethod
    def _defined_methods(node: ast.ClassDef) -> set[str]:
        return {
            item.name
            for item in node.body
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        }


class OpaqueCollaborator(PirnOpaqueValue):
    """A collaborator whose audit form is a summary, not an identity (like ``SimilarityIndex``)."""

    def __init__(self, label: str) -> None:
        self.label = label

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"kind": "collaborator"}


class TestBindingAnOpaqueCollaboratorKeepsEveryToolIdentityKeyed(unittest.TestCase):
    """Property: no named tool replays when a collaborator without a declared identity is bound.

    The audit form of a store, index or client is a summary, so two different
    collaborators can hash equal through it. Every named ``Tool`` class in
    ``pirn_agents.tools`` (the default-identity tools that bind dependencies —
    ``RetrieverTool``, ``PythonExecTool``, ``SqlQueryTool`` — included) must therefore
    come out identity-keyed when one is bound at any of its inputs.
    """

    #: Tools this property must reach; the discovery below failing to find one is a bug.
    required: ClassVar[frozenset[str]] = frozenset(
        {"RetrieverTool", "PythonExecTool", "SqlQueryTool", "ReadFileTool", "HttpRequestTool"}
    )

    @staticmethod
    def _named_tools() -> list[type[Tool]]:
        """Import ``pirn_agents.tools`` and return each named, closure-free ``Tool`` class."""
        import pirn_agents.tools as tools_package

        for module in pkgutil.walk_packages(tools_package.__path__, "pirn_agents.tools."):
            with contextlib.suppress(ImportError):
                importlib.import_module(module.name)
        found: list[type[Tool]] = []
        for tool_type in TestContentIdentifiedCapabilitiesHashEveryInput._all_subclasses(Tool):
            if not tool_type.__module__.startswith("pirn_agents."):
                continue
            if DefinitionReference.of(tool_type) is None:
                continue
            found.append(tool_type)
        return sorted(found, key=lambda tool_type: tool_type.__qualname__)

    def test_discovery_reaches_the_tools_that_bind_dependencies(self) -> None:
        names = {tool_type.__name__ for tool_type in self._named_tools()}

        assert self.required <= names, sorted(self.required - names)

    def test_an_opaque_collaborator_at_any_input_keeps_the_capability_identity_keyed(
        self,
    ) -> None:
        for tool_type in self._named_tools():
            for name in TestContentIdentifiedCapabilitiesHashEveryInput._parameters(
                tool_type.process
            ):
                with self.subTest(tool=tool_type.__name__, input=name):
                    first = ToolFactory(tool_type, bound={name: OpaqueCollaborator("a")})
                    second = ToolFactory(tool_type, bound={name: OpaqueCollaborator("b")})

                    assert not isinstance(first.__pirn_canonical__(), dict)
                    assert ContentHasher.hash(first) != ContentHasher.hash(second)
