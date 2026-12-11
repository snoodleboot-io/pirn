"""Content identity of tool capabilities (PIR-840).

A capability travels as a :class:`ToolFactory` value, so its content hash is part of
the replay key of every knot that holds one. These tests pin, at the hash level,
when that hash is a content hash (equal for equal capabilities, in any process) and
when it stays the per-instance identity token (the safe direction). The
two-interpreter proof is ``test_cross_process_tool_replay.py``.
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any, ClassVar

import pytest
from pirn.core.content_hasher import ContentHasher
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pydantic import BaseModel

from pirn_agents.specializations.routing.route_candidate import RouteCandidate
from pirn_agents.specializations.structured_output.extraction_tool import ExtractionTool
from pirn_agents.testing.stub_tool import StubTool
from pirn_agents.tools.calculator.calculator_tool import CalculatorTool
from pirn_agents.tools.filesystem.read_file_tool import ReadFileTool
from pirn_agents.tools.function_tool import FunctionTool
from pirn_agents.tools.tool import Tool
from pirn_agents.tools.tool_decorator import ToolDecorator
from pirn_agents.tools.tool_factory import ToolFactory
from pirn_agents.tools.toolset import Toolset


class EchoTool(Tool):
    """Echo the text."""

    tool_name: ClassVar[str] = "echo"

    def __init__(self, *, text: Knot | str, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(text=text, _config=_config, **kwargs)

    async def process(self, text: str, **_: Any) -> str:
        return text


class ShoutTool(Tool):
    """Echo the text."""

    tool_name: ClassVar[str] = "echo"

    def __init__(self, *, text: Knot | str, _config: KnotConfig, **kwargs: Any) -> None:
        super().__init__(text=text, _config=_config, **kwargs)

    async def process(self, text: str, **_: Any) -> str:
        return text.upper()


class KeyDroppingTool(Tool):
    """Read a file for a tenant, but leave the tenant out of its identity."""

    def __init__(
        self, *, path: Knot | str, tenant: Knot | str, _config: KnotConfig, **kwargs: Any
    ) -> None:
        super().__init__(path=path, tenant=tenant, _config=_config, **kwargs)

    @classmethod
    def content_identity(cls, bound: Mapping[str, Any]) -> Mapping[str, Any] | None:
        """Drop ``tenant``: the factory must refuse a shortened identity."""
        return {key: value for key, value in bound.items() if key != "tenant"}

    async def process(self, path: str, tenant: str, **_: Any) -> str:
        return f"{tenant}:{path}"


class CanonicalState:
    """Injected state that declares its own identity."""

    def __init__(self, tenant: str) -> None:
        self.tenant = tenant

    def __pirn_canonical__(self) -> dict[str, str]:
        """The tenant is this state's whole identity."""
        return {"tenant": self.tenant}


class AddArguments(BaseModel):
    a: int
    b: int


class AuditCollapsingFactory(ToolFactory):
    """A factory whose audit form and token are constants."""

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"tool": "constant"}

    def _pirn_identity_token(self) -> str:
        return "constant"


def plain_add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b


def other_add(a: int, b: int) -> int:
    """Add two integers."""
    return a + b + 1


def tenant_add(a: int, b: int, tenant: str = "prod") -> str:
    """Add two integers for a tenant."""
    return f"{tenant}:{a + b}"


def object_default(a: int, sentinel: object = object()) -> int:
    """A default with no content form."""
    return a


def stateful_add(a: int, state: Any = None) -> int:
    """Add with injected state."""
    return a


def wrapped(fn: Callable[..., int]) -> Callable[..., int]:
    """A ``functools.wraps`` decorator: the wrapper hides ``fn`` behind ``__wrapped__``."""

    # design-decision-override: a wraps-decorated function is the case under test.
    @functools.wraps(fn)
    def wrapper(a: int, b: int) -> int:
        return fn(a, b)

    return wrapper


def closing_over(offset: int) -> Callable[[int, int], int]:
    """Return a closure over ``offset``."""

    # design-decision-override: a closure is the case under test.
    def add_offset(a: int, b: int) -> int:
        return a + b + offset

    return add_offset


wrapped_add = wrapped(plain_add)
closure_add = closing_over(1)
lambda_add = lambda a, b: a + b  # noqa: E731  # a lambda is the case under test

generated_tool = ToolFactory.schema_declared_class(
    "generated_tool",
    {"type": "object", "properties": {"text": {"type": "string"}}},
    plain_add,
)


def is_content(value: Any) -> bool:
    """Whether ``value`` canonicalises to a content form rather than an identity token."""
    return isinstance(value.__pirn_canonical__(), dict)


def make_local_tool() -> type[Tool]:
    """Return a tool class defined per call (a ``<locals>`` qualname)."""

    # design-decision-override: a factory-local class is the case under test.
    class LocalTool(EchoTool):
        """Echo the text."""

    return LocalTool


# --------------------------------------------------------------------- knot classes


def test_a_named_tool_class_is_content_identified_and_equal_across_factories() -> None:
    # Arrange
    first, second = ToolFactory(EchoTool), ToolFactory(EchoTool)

    # Act
    hashes = ContentHasher.hash(first), ContentHasher.hash(second)

    # Assert
    assert is_content(first)
    assert hashes[0] == hashes[1]


def test_two_classes_with_the_same_declaration_but_different_behaviour_differ() -> None:
    # Arrange — same name, description and parameters; different process().
    echo, shout = ToolFactory(EchoTool), ToolFactory(ShoutTool)

    # Act / Assert
    assert echo.declaration() == shout.declaration()
    assert ContentHasher.hash(echo) != ContentHasher.hash(shout)


def test_a_factory_local_class_stays_identity_keyed() -> None:
    # Arrange
    first, second = ToolFactory(make_local_tool()), ToolFactory(make_local_tool())

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_a_module_level_class_generated_around_a_callable_stays_identity_keyed() -> None:
    # Arrange — the module binds the generated class, but its process() is a closure.
    first, second = ToolFactory(generated_tool), ToolFactory(generated_tool)

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_the_declaration_is_part_of_the_identity() -> None:
    # Arrange
    base = ToolFactory(EchoTool)

    # Act
    renamed = base.named("echo_two")
    redescribed = base.named("echo", description="Say it back.")

    # Assert
    assert len({ContentHasher.hash(f) for f in (base, renamed, redescribed)}) == 3


# --------------------------------------------------------------------- bound inputs


def test_a_bound_root_is_hashed_so_the_same_root_matches_and_another_differs(
    tmp_path: Path,
) -> None:
    # Arrange
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    # Act
    same = ContentHasher.hash(ReadFileTool.bind(root=str(tmp_path / "a")))
    again = ContentHasher.hash(ReadFileTool.bind(root=str(tmp_path / "a")))
    other = ContentHasher.hash(ReadFileTool.bind(root=str(tmp_path / "b")))

    # Assert
    assert same == again
    assert same != other


def test_a_relative_root_is_hashed_as_the_directory_it_resolves_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange — the same relative root from two working directories, and a Path.
    for cwd in ("one", "two"):
        (tmp_path / cwd / "data").mkdir(parents=True)
    monkeypatch.chdir(tmp_path / "one")
    from_one = ContentHasher.hash(ReadFileTool.bind(root="data"))
    as_path = ContentHasher.hash(ReadFileTool.bind(root=Path("data")))
    as_absolute = ContentHasher.hash(ReadFileTool.bind(root=str(tmp_path / "one" / "data")))

    # Act
    monkeypatch.chdir(tmp_path / "two")
    from_two = ContentHasher.hash(ReadFileTool.bind(root="data"))

    # Assert
    assert from_one == as_path == as_absolute
    assert from_one != from_two


def test_a_root_that_does_not_resolve_stays_identity_keyed(tmp_path: Path) -> None:
    # Arrange
    missing = str(tmp_path / "missing")

    # Act
    factory = ToolFactory(ReadFileTool, bound={"root": missing})

    # Assert
    assert not is_content(factory)


def test_a_bound_value_with_no_canonical_form_keeps_the_capability_identity_keyed() -> None:
    # Arrange
    first = ToolFactory(EchoTool, bound={"text": object()})
    second = ToolFactory(EchoTool, bound={"text": object()})

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_a_hook_that_drops_a_bound_input_keeps_the_capability_identity_keyed() -> None:
    # Arrange
    prod = ToolFactory(KeyDroppingTool, bound={"tenant": "prod"})
    test = ToolFactory(KeyDroppingTool, bound={"tenant": "test"})

    # Act / Assert
    assert not is_content(prod)
    assert ContentHasher.hash(prod) != ContentHasher.hash(test)


def test_defaults_are_part_of_the_identity() -> None:
    # Arrange
    base = ToolFactory(EchoTool)

    # Act
    defaulted = base.defaults(text="hi")
    other = base.defaults(text="ho")

    # Assert
    assert len({ContentHasher.hash(f) for f in (base, defaulted, other)}) == 3


# --------------------------------------------------------------------- factory subclasses


def test_a_factory_subclass_that_does_not_declare_its_content_form_stays_identity_keyed() -> None:
    # Arrange — StubTool carries its own result; the base content form would not see it.
    first, second = StubTool(result="a"), StubTool(result="a")

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_an_audit_or_token_override_cannot_collapse_the_identity_form() -> None:
    # Arrange
    first = AuditCollapsingFactory(make_local_tool())
    second = AuditCollapsingFactory(make_local_tool())

    # Act / Assert
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_the_audit_form_is_unchanged() -> None:
    # Arrange
    factory = ToolFactory(EchoTool)

    # Act
    audit = factory._pirn_audit_dict()  # pyright: ignore[reportPrivateUsage]  # the audit contract is the subject

    # Assert
    assert audit["tool"] == "echo"
    assert audit["definition"].endswith("test_tool_content_identity.EchoTool")


def test_an_extraction_tool_is_identified_by_its_declaration() -> None:
    # Arrange
    def build(schema: Mapping[str, Any]) -> ExtractionTool:
        return ExtractionTool(name="extract", description="d", parameters_schema=schema)

    # Act
    first, again = build({"type": "object"}), build({"type": "object"})
    other = build({"type": "object", "properties": {"x": {"type": "string"}}})

    # Assert
    assert is_content(first)
    assert ContentHasher.hash(first) == ContentHasher.hash(again)
    assert ContentHasher.hash(first) != ContentHasher.hash(other)


# --------------------------------------------------------------------- @tool functions


def decorate(fn: Callable[..., Any], **options: Any) -> FunctionTool:
    """Decorate ``fn`` as a tool without rebinding its module name."""
    if options:
        decorator = ToolDecorator.decorate(**options)
        return decorator(fn)
    return ToolDecorator.decorate(fn)


def test_a_module_level_function_tool_is_content_identified_and_stable() -> None:
    # Arrange
    first, second = decorate(plain_add), decorate(plain_add)

    # Act / Assert
    assert is_content(first)
    assert ContentHasher.hash(first) == ContentHasher.hash(second)


def test_two_functions_with_the_same_declaration_differ() -> None:
    # Arrange
    first, second = decorate(plain_add, name="add"), decorate(other_add, name="add")

    # Act / Assert
    assert first.declaration() == second.declaration()
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


@pytest.mark.parametrize(
    "fn",
    [lambda_add, closure_add, wrapped_add, object_default],
    ids=["lambda", "closure", "functools-wraps", "non-plain-default"],
)
def test_a_function_without_a_stable_form_stays_identity_keyed(fn: Callable[..., Any]) -> None:
    # Arrange
    first, second = decorate(fn, name="add"), decorate(fn, name="add")

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_plain_default_values_are_hashed(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    prod = ContentHasher.hash(decorate(tenant_add))

    # Act — the same function object with another default, as an import elsewhere would see it.
    monkeypatch.setattr(tenant_add, "__defaults__", ("test",))
    test = ContentHasher.hash(decorate(tenant_add))

    # Assert
    assert prod != test


def test_an_args_model_is_named_in_the_identity() -> None:
    # Arrange
    def local_model() -> type[BaseModel]:
        # design-decision-override: a <locals> model is the case under test.
        class LocalArguments(BaseModel):
            a: int
            b: int

        return LocalArguments

    # Act
    named = decorate(plain_add, args_model=AddArguments)
    unnamed = decorate(plain_add, args_model=local_model())

    # Assert
    assert is_content(named)
    assert ContentHasher.hash(named) != ContentHasher.hash(decorate(plain_add))
    assert not is_content(unnamed)


def test_plain_state_keeps_a_function_tool_identity_keyed() -> None:
    # Arrange
    first = decorate(stateful_add, state={"tenant": "prod"})
    second = decorate(stateful_add, state={"tenant": "prod"})

    # Act / Assert
    assert not is_content(first)
    assert ContentHasher.hash(first) != ContentHasher.hash(second)


def test_canonical_state_is_hashed() -> None:
    # Arrange
    prod = decorate(stateful_add, state=CanonicalState("prod"))
    again = decorate(stateful_add, state=CanonicalState("prod"))
    test = decorate(stateful_add, state=CanonicalState("test"))

    # Act / Assert
    assert is_content(prod)
    assert ContentHasher.hash(prod) == ContentHasher.hash(again)
    assert ContentHasher.hash(prod) != ContentHasher.hash(test)


def test_permissions_are_part_of_a_function_tools_identity() -> None:
    # Arrange
    plain = decorate(plain_add)

    # Act
    mutating = decorate(plain_add, mutating=True)

    # Assert
    assert ContentHasher.hash(plain) != ContentHasher.hash(mutating)


def test_a_main_function_without_a_script_file_stays_identity_keyed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange — pretend plain_add lives in a file-less __main__ (a REPL or ``-c``).
    main = __import__("__main__")
    monkeypatch.setattr(plain_add, "__module__", "__main__")
    monkeypatch.setattr(main, "plain_add", plain_add, raising=False)
    monkeypatch.delattr(main, "__file__", raising=False)

    # Act
    tool = decorate(plain_add)

    # Assert
    assert not is_content(tool)


# --------------------------------------------------------------------- containers


def test_a_toolset_hashes_through_each_capabilitys_identity(tmp_path: Path) -> None:
    # Arrange — same tool names, different roots: the measured false match.
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    # Act
    root_a = Toolset([CalculatorTool, ReadFileTool.bind(root=str(tmp_path / "a"))])
    again = Toolset([CalculatorTool, ReadFileTool.bind(root=str(tmp_path / "a"))])
    root_b = Toolset([CalculatorTool, ReadFileTool.bind(root=str(tmp_path / "b"))])

    # Assert
    assert root_a._pirn_audit_dict() == root_b._pirn_audit_dict()  # pyright: ignore[reportPrivateUsage]  # names only, unchanged
    assert ContentHasher.hash(root_a) == ContentHasher.hash(again)
    assert ContentHasher.hash(root_a) != ContentHasher.hash(root_b)


def test_a_route_candidate_hashes_through_its_capabilitys_identity(tmp_path: Path) -> None:
    # Arrange
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()

    # Act
    root_a = RouteCandidate(name="files", tool=ReadFileTool.bind(root=str(tmp_path / "a")))
    root_b = RouteCandidate(name="files", tool=ReadFileTool.bind(root=str(tmp_path / "b")))

    # Assert
    assert ContentHasher.hash(root_a) != ContentHasher.hash(root_b)


def test_the_environment_does_not_reach_a_content_form() -> None:
    # Arrange — a credential in the environment must never be what makes hashes differ.
    before = ContentHasher.hash(ToolFactory(EchoTool))

    # Act
    os.environ["PIRN_TEST_SECRET"] = "sk-secret"
    try:
        after = ContentHasher.hash(ToolFactory(EchoTool))
    finally:
        del os.environ["PIRN_TEST_SECRET"]

    # Assert
    assert before == after
