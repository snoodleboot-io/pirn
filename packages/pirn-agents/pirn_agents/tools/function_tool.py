"""``FunctionTool`` — the capability the ``@ToolDecorator.decorate`` decorator produces.

``@ToolDecorator.decorate`` is ``@KnotFactory.knot`` plus a declaration (ADR agents-speaks-core, WS1): the
decorated function becomes the ``process()`` of a generated
:class:`~pirn_agents.tools.tool.Tool` subclass, exactly as
:class:`~pirn.core.knot_factory.KnotFactory.create` does for ``@KnotFactory.knot`` — the
function's signature is the knot's input contract, a sync function runs via
``asyncio.to_thread``, an async-generator function is drained — and the
resulting :class:`~pirn_agents.tools.tool_factory.ToolFactory` carries the
extras only a function-backed tool has: the wrapped ``fn``, a ``return_schema``
from the return annotation, the ``stateful``/``state`` facet for an injected
resource, and :meth:`describe`.

It is constructed by :class:`~pirn_agents.tools.tool_decorator.ToolDecorator` —
not instantiated directly.
"""

from __future__ import annotations

import inspect
from collections.abc import Callable, Mapping
from types import FunctionType
from typing import Any

from pirn.core.knot import Knot

from pirn_agents._internal.json_shape import JsonShape
from pirn_agents.tools.declared_identity import DeclaredIdentity
from pirn_agents.tools.definition_reference import DefinitionReference
from pirn_agents.tools.tool_factory import ToolFactory


class FunctionTool(ToolFactory):
    """A :class:`ToolFactory` over a ``Tool`` subclass generated from a plain function."""

    def __init__(
        self,
        knot_class: type[Knot],
        *,
        fn: Callable[..., Any],
        return_schema: Mapping[str, Any] | None = None,
        state: Any | None = None,
        is_stateful: bool = False,
        stream_fn: Callable[..., Any] | None = None,
        args_model: type[object] | None = None,
    ) -> None:
        super().__init__(knot_class, fn=fn)
        self._return_schema = dict(return_schema) if return_schema is not None else None
        self._state = state
        self._is_stateful = is_stateful
        self._stream_fn = stream_fn
        self._args_model = args_model

    @property
    def return_schema(self) -> Mapping[str, Any] | None:
        """JSON Schema fragment for the return value, or ``None`` if untyped."""
        return self._return_schema

    @property
    def stateful(self) -> bool:
        """Whether this tool carries injected state across calls."""
        return self._is_stateful

    @property
    def state(self) -> Any | None:
        """The injected state/resource object, or ``None``."""
        return self._state

    def stream(self, arguments: Mapping[str, Any]) -> Any:
        """Return the async iterator of partial results for ``arguments``.

        Raises:
            TypeError: If this tool is not a streaming (async-generator) tool.
        """
        if self._stream_fn is None:
            raise TypeError(f"tool {self.name!r} is not a streaming tool")
        return self._stream_fn(**self.resolve_arguments(arguments))

    def describe(self) -> dict[str, Any]:
        """Return the full tool descriptor: name, description, params, returns, perms.

        ``returns`` is present only when the return type is annotated;
        ``permissions`` only when non-default. The neutral core is this tool's
        :class:`~pirn_agents.tools.tool_declaration.ToolDeclaration`, so it is
        the same triple — same keys, same order — that
        :meth:`pirn_agents.tools.toolset.Toolset.schema` emits.
        """
        descriptor: dict[str, Any] = self.declaration().to_payload()
        if self._return_schema is not None:
            descriptor["returns"] = dict(self._return_schema)
        fragment = self.permissions.as_schema_fragment()
        if fragment:
            descriptor["permissions"] = fragment
        return descriptor

    def _content_form(self) -> dict[str, Any] | None:
        """Content-identify the tool only when every behavioural input has a stable form (PIR-840).

        The generated knot class is named after ``fn`` but the module binds
        the tool, not the class, so the function is the definition.  The tool
        stays identity-keyed (``None``) unless all of these hold:

        * ``fn`` is a plain function with a unique, process-independent name
          (:class:`~pirn_agents.tools.definition_reference.DefinitionReference`):
          not a lambda, a ``<locals>`` closure, a bound method, a partial, a
          callable object, a shadowed definition, or a ``__main__`` function
          without a script file.  A ``__main__`` function is named by the
          resolved absolute script path, so another script refuses;
        * ``fn`` has no closure and no ``__wrapped__``.  A ``functools.wraps``
          decorator copies the wrapped qualname, so without this rule a wrapper
          closing over config (``@scoped(os.environ["TENANT"])``) would hash
          equal for every value of that config;
        * every default argument value is plain data (``None``, ``bool``,
          ``int``, ``float``, ``str``, and lists/tuples/str-keyed dicts of
          them), and the defaults are hashed.  A signature-derived declaration
          shows them already, but an ``args_model`` tool's declaration is the
          model's schema, so a default on a parameter beside the model (one
          ``fn`` reads but the model doesn't name) appears nowhere else;
        * any ``args_model`` has a unique name.  Its validator is always derived
          from the model, so there is no free-standing validator to name;
        * any injected ``state`` defines ``__pirn_canonical__``, so its author
          has declared what identifies it.  State without one (a connection, a
          client, a mutable dict) keeps the tool identity-keyed.

        Accepted limits (PIR-840, Q7): the function body is not digested, and
        module globals the body reads are not hashed.  An edited body, or a
        changed global, at an unchanged module path or script path still
        matches, the same as a knot's ``process`` in core replay.
        """
        fn = self.fn
        if not inspect.isfunction(fn) or fn.__closure__ or "__wrapped__" in vars(fn):
            return None
        reference = DefinitionReference.of(fn, unwrap_binding=FunctionTool._unwrap_binding)
        if reference is None:
            return None
        fn_defaults = FunctionTool._defaults_identity(fn)
        if fn_defaults is None:
            return None
        model_reference: str | None = None
        if self._args_model is not None:
            model_reference = DefinitionReference.of(self._args_model)
            if model_reference is None:
                return None
        state_hash: dict[str, str] | None = None
        state: object = self._state
        if state is not None:
            if not hasattr(type(state), "__pirn_canonical__"):
                return None
            state_hash = DeclaredIdentity.hashes({"state": state})
            if state_hash is None:
                return None
        form = self._declared_form(reference)
        if form is None:
            return None
        return {
            **form,
            "fn_defaults": fn_defaults,
            "args_model": model_reference,
            "return_schema": self._return_schema,
            "permissions": self.permissions,
            "streaming": self.streaming,
            "stateful": self._is_stateful,
            "state": state_hash,
        }

    @staticmethod
    def _unwrap_binding(bound: object) -> object:
        """Map a module binding to the function it stands for (the decorator rebinds names)."""
        return bound.fn if isinstance(bound, FunctionTool) else bound

    @staticmethod
    def _defaults_identity(fn: FunctionType) -> dict[str, Any] | None:
        """Return ``fn``'s default values as plain data, or ``None`` if any has no content form."""
        positional = list(fn.__defaults__) if fn.__defaults__ is not None else None
        keyword = dict(fn.__kwdefaults__) if fn.__kwdefaults__ is not None else None
        if not FunctionTool._is_plain_data([positional, keyword]):
            return None
        return {"positional": positional, "keyword": keyword}

    @staticmethod
    def _is_plain_data(value: object) -> bool:
        """Return whether ``value`` is JSON-like data whose hash fully describes it."""
        if value is None or isinstance(value, (bool, int, float, str)):
            return True
        if JsonShape.is_list_or_tuple(value):
            return all(FunctionTool._is_plain_data(item) for item in value)
        if JsonShape.is_any_mapping(value):
            return all(
                isinstance(key, str) and FunctionTool._is_plain_data(item)
                for key, item in value.items()
            )
        return False

    def __repr__(self) -> str:
        return f"<FunctionTool name={self.name!r}>"
