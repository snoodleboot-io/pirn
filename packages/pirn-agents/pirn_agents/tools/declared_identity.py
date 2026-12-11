"""``DeclaredIdentity`` — whether a value's content hash fully identifies it.

A content-identified tool capability (PIR-840) hashes its bound inputs, defaults
and injected state, and replay serves a recording to any capability whose hash
matches.  A hash is only an identity if it covers everything about the value
that can change what a call does.  :meth:`pirn.core.content_hasher.ContentHasher.hash`
does not promise that: for a ``PirnOpaqueValue`` with no ``__pirn_canonical__``
it hashes the *audit* form, which is a summary (``SimilarityIndex`` audits as
``{"size": n}``), and for a pydantic model it hashes ``model_dump``, which omits
excluded fields and private attributes.  Two different collaborators can
therefore hash equal.

:meth:`DeclaredIdentity.hashes` hashes only values whose canonical form is
declared to be their identity, and returns ``None`` otherwise, which callers
treat as "stay identity-keyed":

* plain data (``None``, ``bool``, ``int``, ``float``, ``str``, ``bytes``) and
  builtin lists, tuples, sets and str-keyed dicts of declared values;
* any value whose type defines ``__pirn_canonical__`` — its author has stated
  what identifies it (a connector's is its per-instance identity token);
* a pydantic model with no private attributes, no excluded fields, no custom
  serialisers, and declared values in every field and extra.

Everything else — a store, an index, a client, a dataclass, an enum — has no
declared identity.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.content_hasher import ContentHasher
from pirn.exceptions.unhashable_value_error import UnhashableValueError
from pydantic import BaseModel

from pirn_agents._internal.json_shape import JsonShape


class DeclaredIdentity:
    """Hash values whose canonical form is declared to be their whole identity."""

    @staticmethod
    def hashes(values: Mapping[str, Any]) -> dict[str, str] | None:
        """Return ``{name: strict content hash}``, or ``None`` if any value lacks a declared identity.

        Args:
            values: The values to hash, by name.

        Returns:
            The strict content hash of each value, or ``None`` when any value is
            not :meth:`is_declared` or has no canonical form at all.
        """
        if not all(DeclaredIdentity.is_declared(values[name]) for name in values):
            return None
        try:
            return {name: ContentHasher.hash(values[name], strict=True) for name in values}
        except UnhashableValueError:
            return None

    @staticmethod
    def is_declared(value: object) -> bool:
        """Return whether ``value``'s content hash covers everything that identifies it."""
        if value is None or isinstance(value, (bool, int, float, str, bytes)):
            return True
        if hasattr(type(value), "__pirn_canonical__"):
            return True
        if isinstance(value, BaseModel):
            return DeclaredIdentity._is_declared_model(value)
        if JsonShape.is_list_tuple_or_set(value):
            return all(DeclaredIdentity.is_declared(item) for item in value)
        if JsonShape.is_any_mapping(value) and isinstance(value, dict):
            return all(
                isinstance(key, str) and DeclaredIdentity.is_declared(item)
                for key, item in value.items()
            )
        return False

    @staticmethod
    def _is_declared_model(model: BaseModel) -> bool:
        """Whether ``model_dump`` carries every field of ``model`` and each field is declared."""
        model_type = type(model)
        if model_type.__private_attributes__:
            return False
        decorators = model_type.__pydantic_decorators__
        if decorators.model_serializers or decorators.field_serializers:
            return False
        if any(field.exclude for field in model_type.model_fields.values()):
            return False
        fields = vars(model)
        extra = model.__pydantic_extra__ or {}
        return all(
            DeclaredIdentity.is_declared(fields[name]) for name in model_type.model_fields
        ) and all(DeclaredIdentity.is_declared(item) for item in extra.values())
