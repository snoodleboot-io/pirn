"""``IdentityFieldPlan`` — which fields of a model or dataclass type can hide an identity.

A pydantic dump reduces an opaque value to its audit view: a connector to
``{connector, has_credential}``, a :class:`~pirn.core.pirn_opaque_value.PirnOpaqueValue`
to whatever its ``_pirn_audit_dict`` emits.  The audit view is not the value's
hash identity when the value defines ``__pirn_canonical__``, so a model hashed
through its dump cannot tell two such values apart (PIR-853).

:class:`~pirn.core.hooked_value_collector.HookedValueCollector` recovers those
identities by walking the model's raw field values.  Walking every field of
every model would cost a pass over all of its data, on the engine's hot path,
for the vast majority of models that cannot hold such a value at all.  This
class decides, once per class and from its field annotations, which fields
*can*; a ``Row(id: int, name: str, score: float, tags: list[str])`` gets an
empty plan and is never walked.
"""

from __future__ import annotations

import dataclasses
import datetime
import decimal
import enum
import fractions
import ipaddress
import pathlib
import re
import types
import typing
import uuid
from collections.abc import Callable
from typing import Any, ClassVar, ForwardRef, TypeVar

from pydantic import BaseModel, PlainSerializer, WrapSerializer
from pydantic.fields import FieldInfo

from pirn.core.shape_guard import ShapeGuard


class IdentityFieldPlan:
    """Per-class plans of the fields whose raw value can carry a hash identity.

    A field is in the plan when its annotation admits a value whose dump is not
    its whole identity:

    * ``Any``, ``object``, a type variable, an unresolved forward reference or
      a bare container, any of which can hold anything;
    * a class with ``__pirn_canonical__``, an opaque class (one pydantic cannot
      serialise natively, or a ``PirnOpaqueValue``), or a callable;
    * a model or dataclass type from which such a field is reachable;
    * a container, union or ``Annotated`` form whose arguments include one.

    It is left out when it can only hold plain data — ``str``, numbers,
    ``datetime``, ``Decimal``, ``UUID``, paths, enums, pydantic's own types,
    ``type`` objects, literals and containers of those — when it is excluded
    from the dump (``Field(exclude=True)``), or when a serializer decides its
    form (a ``field_serializer``, or a ``PlainSerializer``/``WrapSerializer``
    annotation).  A serializer is the author's statement of what the field is,
    and it is respected.  A model with a ``model_serializer`` gets an empty
    plan for the same reason.

    Plans are cached by class.  Class graphs may be cyclic (a ``Node`` holding
    a ``Node | None``); whether a class reaches an identity-capable field is
    answered by a full reachability search, never by cutting a cycle short, so
    a cached answer never depends on which class was asked first.
    """

    #: Leaf types pydantic serialises natively and whose dump is their whole
    #: content.  Subclasses count too, unless they define ``__pirn_canonical__``.
    _plain_leaf_types: ClassVar[tuple[type, ...]] = (
        str,
        bytes,
        bytearray,
        int,
        float,
        complex,
        types.NoneType,
        datetime.date,
        datetime.time,
        datetime.timedelta,
        datetime.tzinfo,
        decimal.Decimal,
        fractions.Fraction,
        uuid.UUID,
        pathlib.PurePath,
        enum.Enum,
        re.Pattern,
        ipaddress.IPv4Address,
        ipaddress.IPv6Address,
        ipaddress.IPv4Network,
        ipaddress.IPv6Network,
        ipaddress.IPv4Interface,
        ipaddress.IPv6Interface,
    )

    #: Top-level packages whose own classes are plain pydantic types
    #: (``SecretStr``, ``AnyUrl``, ...).
    _plain_leaf_packages: ClassVar[frozenset[str]] = frozenset({"pydantic", "pydantic_core"})

    _model_plans: ClassVar[dict[type, tuple[str, ...]]] = {}
    _dataclass_plans: ClassVar[dict[type, tuple[str, ...]]] = {}
    _reachable: ClassVar[dict[type, bool]] = {}

    @staticmethod
    def model_fields(model_type: type[BaseModel]) -> tuple[str, ...]:
        """Names of ``model_type``'s fields that can carry a hash identity.

        Args:
            model_type: A pydantic model class.

        Returns:
            The field names to walk, in declaration order; empty when no field
            can hold such a value.
        """
        plan = IdentityFieldPlan._model_plans.get(model_type)
        if plan is None:
            plan = IdentityFieldPlan._plan(model_type)
            IdentityFieldPlan._model_plans[model_type] = plan
        return plan

    @staticmethod
    def dataclass_fields(dataclass_type: type) -> tuple[str, ...]:
        """Names of a dataclass type's fields that can carry a hash identity.

        Covers stdlib and pydantic dataclasses alike.

        Args:
            dataclass_type: A dataclass class.

        Returns:
            The field names to walk, in declaration order.
        """
        plan = IdentityFieldPlan._dataclass_plans.get(dataclass_type)
        if plan is None:
            plan = IdentityFieldPlan._plan(dataclass_type)
            IdentityFieldPlan._dataclass_plans[dataclass_type] = plan
        return plan

    @staticmethod
    def _plan(owner: type) -> tuple[str, ...]:
        return tuple(
            name
            for name, annotation in IdentityFieldPlan._field_annotations(owner)
            if IdentityFieldPlan._annotation_may_hold(annotation)
        )

    @staticmethod
    def _annotation_may_hold(annotation: object) -> bool:
        """Whether a field annotated ``annotation`` can carry a hash identity."""
        direct, refs = IdentityFieldPlan._scan(annotation)
        return direct or any(IdentityFieldPlan._reaches(ref) for ref in refs)

    @staticmethod
    def _reaches(owner: type) -> bool:
        """Whether any identity-capable field is reachable from ``owner``'s fields."""
        cached = IdentityFieldPlan._reachable.get(owner)
        if cached is not None:
            return cached
        found = False
        seen = {owner}
        pending = [owner]
        while pending and not found:
            current = pending.pop()
            for _, annotation in IdentityFieldPlan._field_annotations(current):
                direct, refs = IdentityFieldPlan._scan(annotation)
                if direct:
                    found = True
                    break
                for ref in refs:
                    if ref not in seen:
                        seen.add(ref)
                        pending.append(ref)
        IdentityFieldPlan._reachable[owner] = found
        return found

    @staticmethod
    def _field_annotations(owner: type) -> list[tuple[str, object]]:
        """``(name, annotation)`` of each field of ``owner`` that its dump renders by default.

        A field whose form a serializer decides, or that the dump excludes, is
        left out.  A pydantic model or dataclass reports resolved annotations;
        a stdlib dataclass whose hints cannot be resolved reports ``Any``.
        """
        # Pydantic models and pydantic dataclasses carry resolved fields and
        # their serializer decorators; both are framework attributes read by name.
        fields: object = getattr(owner, "__pydantic_fields__", None)
        decorators: object = getattr(owner, "__pydantic_decorators__", None)
        if ShapeGuard.is_dict(fields) and decorators is not None:
            return IdentityFieldPlan._pydantic_field_annotations(fields, decorators)
        if dataclasses.is_dataclass(owner):
            try:
                hints = typing.get_type_hints(owner, include_extras=True)
            except Exception:
                # Unresolvable string annotations (a name only importable under
                # TYPE_CHECKING, say): every field may then hold anything.
                hints = {}
            return [(field.name, hints.get(field.name, Any)) for field in dataclasses.fields(owner)]
        return []

    @staticmethod
    def _pydantic_field_annotations(
        fields: dict[object, object], decorators: object
    ) -> list[tuple[str, object]]:
        """Default-serialised fields of a pydantic model or dataclass."""
        # ``DecoratorInfos`` lives in pydantic's private ``_internal`` package,
        # so its two collections are read by name rather than through its type.
        model_serializers: object = getattr(decorators, "model_serializers", {})
        if ShapeGuard.is_dict(model_serializers) and model_serializers:
            return []
        serialized = IdentityFieldPlan._serialized_field_names(decorators)
        if "*" in serialized:
            return []
        annotations: list[tuple[str, object]] = []
        for name, info in fields.items():
            if not isinstance(name, str) or not isinstance(info, FieldInfo):
                continue
            if info.exclude is True or name in serialized:
                continue
            if any(isinstance(item, (PlainSerializer, WrapSerializer)) for item in info.metadata):
                continue
            annotation: object = Any if info.annotation is None else info.annotation
            annotations.append((name, annotation))
        return annotations

    @staticmethod
    def _serialized_field_names(decorators: object) -> set[str]:
        """Names of the fields a ``field_serializer`` renders (``"*"`` for all)."""
        field_serializers: object = getattr(decorators, "field_serializers", {})
        names: set[str] = set()
        if not ShapeGuard.is_dict(field_serializers):
            return names
        for decorator in field_serializers.values():
            info: object = getattr(decorator, "info", None)
            covered: object = getattr(info, "fields", ())
            if ShapeGuard.is_tuple(covered):
                names.update(name for name in covered if isinstance(name, str))
        return names

    @staticmethod
    def _scan(annotation: object) -> tuple[bool, list[type]]:
        """Classify ``annotation``.

        Returns:
            ``(direct, refs)``: ``direct`` when the annotation itself admits an
            identity-carrying value, and ``refs`` the model and dataclass types
            it names, whose own fields decide the rest.
        """
        if annotation is Any or annotation is object:
            return True, []
        if isinstance(annotation, (TypeVar, ForwardRef, str)):
            return True, []
        origin = typing.get_origin(annotation)
        if origin is not None:
            return IdentityFieldPlan._scan_generic(annotation, origin)
        if isinstance(annotation, type):
            return IdentityFieldPlan._scan_class(annotation)
        # ``NewType`` and ``type X = ...`` aliases name the type they stand for.
        supertype: object = getattr(annotation, "__supertype__", None)
        if supertype is not None:
            return IdentityFieldPlan._scan(supertype)
        aliased: object = getattr(annotation, "__value__", None)
        if aliased is not None:
            return IdentityFieldPlan._scan(aliased)
        return True, []

    @staticmethod
    def _scan_generic(annotation: object, origin: object) -> tuple[bool, list[type]]:
        """Classify a parametrised annotation (``list[X]``, ``X | None``, ...)."""
        if origin is typing.Literal or origin is type:
            return False, []
        if origin is Callable:
            return True, []
        arguments = typing.get_args(annotation)
        if origin is typing.Annotated:
            if any(isinstance(item, (PlainSerializer, WrapSerializer)) for item in arguments[1:]):
                return False, []
            return IdentityFieldPlan._scan(arguments[0])
        if not arguments:
            # ``typing.List`` and friends unparametrised: elements are ``Any``.
            return True, []
        direct = False
        refs: list[type] = []
        if isinstance(origin, type) and IdentityFieldPlan._is_user_generic(origin):
            direct, refs = IdentityFieldPlan._scan_class(origin)
        for argument in arguments:
            if argument is Ellipsis:
                continue
            # ``Callable[[A, B], R]`` and ``Concatenate`` carry argument lists.
            nested: list[object] = list(argument) if ShapeGuard.is_list(argument) else [argument]
            for item in nested:
                item_direct, item_refs = IdentityFieldPlan._scan(item)
                direct = direct or item_direct
                refs.extend(item_refs)
        return direct, refs

    @staticmethod
    def _is_user_generic(origin: type[object]) -> bool:
        """Whether a generic's origin is a class whose own instances matter (not a container)."""
        return origin.__module__ not in {
            "builtins",
            "collections",
            "collections.abc",
            "typing",
            "types",
        }

    @staticmethod
    def _scan_class(annotation: type[object]) -> tuple[bool, list[type]]:
        """Classify a plain class annotation."""
        if hasattr(annotation, "__pirn_canonical__"):
            return True, []
        if issubclass(annotation, BaseModel) or dataclasses.is_dataclass(annotation):
            return False, [annotation]
        if issubclass(annotation, IdentityFieldPlan._plain_leaf_types):
            return False, []
        if annotation.__module__.split(".", 1)[0] in IdentityFieldPlan._plain_leaf_packages:
            return False, []
        # A bare container, an opaque value, or any class pydantic only checks
        # with ``isinstance``: it may hold, or be, a value with an identity.
        return True, []
