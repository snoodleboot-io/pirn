"""RunRecordJson — the JSON every ``RunHistory`` backend writes for a record."""

from __future__ import annotations

import asyncio
import base64
import dataclasses
import json
import math
import re
import typing
from datetime import date, time, timedelta
from decimal import Decimal
from enum import Enum
from pathlib import PurePath
from typing import Any, ClassVar, TypeVar
from uuid import UUID

import pydantic_core
from pydantic import BaseModel

from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.run_outputs import RunOutputs
from pirn.core.shape_guard import ShapeGuard


class RunRecordJson:
    """Encode a ``RunResult`` or ``KnotLineage`` as the JSON a history stores.

    A persistent ``RunHistory`` keeps an **audit view** of a run, not the run's
    values. ``RunResult.outputs`` is written as its knots' output *hashes*
    (``{"__pirn_output_hashes__": {knot_id: output_hash}}``, PIR-904), never
    their values. Open fields elsewhere (``KnotLineage.extra``) hold whatever the
    knots put there, and many of
    those values have no JSON form at all: a ``Payload`` around live state, a
    numpy array, bytes that are not UTF-8. The typed value is not lost, because
    the engine ``put``s every ``Ok`` value into the ``DataStore`` under its
    content hash before the run is recorded, and ``KnotLineage.output_hash``
    names it. Replay reads it back from there (``ReplaySession``) and never from
    ``outputs``. So this encoder's job is to describe each value faithfully
    enough to audit, and to **never raise**: an exception in ``record_run``
    arrives after all the work is done, and it would lose the run's lineage.

    **Ordinary values are pydantic's.** A record whose values all have a JSON
    form is written byte for byte as ``record.model_dump_json()`` writes it:
    ``exclude``, aliases, ``field_serializer`` and ``computed_field`` honoured,
    ``Z`` datetimes, ISO-8601 durations, compact separators. Only values in an
    *open* field — one typed ``Any``, ``object``, a ``TypeVar`` or a plain
    dataclass, such as ``RunResult.outputs`` or ``KnotLineage.extra`` — are
    rewritten first, and only where needed (an untouched value is passed through
    as the same object):

    ============================  ===================================================
    Value in an open field        Written as
    ============================  ===================================================
    ``PirnOpaqueValue``           ``{"__pirn_audit__": "<module.qualname>",
                                  "view": <_pirn_audit_dict(), rewritten>}`` —
                                  checked first, because many opaque values are
                                  dataclasses, and pydantic's inference would
                                  otherwise write their fields (a
                                  ``CredentialRef``'s secret among them)
    ``bytes``/``bytearray``/      ``{"__bytes_b64__": "<base64>"}``
    ``memoryview``
    numpy scalar                  its ``.item()``
    ``int`` past                  ``{"__pirn_value__": "builtins.int", "bits": n}``;
    :attr:`max_int_bits`          a longer number would not read back
    ``str`` that is not valid     the invalid code points ``backslashreplace``-d
    UTF-8 (a lone surrogate)
    a container or dataclass      rebuilt around its rewritten items
    holding any of the above
    anything without a JSON form  ``{"__pirn_value__": "<module.qualname>"}``, plus
                                  ``shape`` and ``dtype`` when the value exposes
                                  them (numpy, arrow, torch). The value itself is
                                  never written.
    ============================  ===================================================

    Every string has its NUL characters written as the six characters
    ``\\u0000`` rather than as a JSON NUL escape, which Postgres ``JSONB``
    rejects. A non-finite float is ``null``, as pydantic writes it.

    If pydantic still fails — a typed ``str`` field holding a lone surrogate, a
    user ``field_serializer`` that raises — the record is encoded by a
    field-by-field walk with the same rules (``exclude``, aliases and computed
    fields honoured, serialisers not), and if even that cannot be written, each
    unwritable top-level field is emptied. A container met again inside itself,
    a structure nested deeper than :attr:`max_depth`, or a value whose own
    description raises is written as its ``__pirn_value__`` descriptor.

    Every backend (SQLite, DuckDB, Postgres, and ``InMemoryHistory`` with
    ``round_trip=True``) writes this one form; it parses with
    ``RunResult.model_validate_json`` / ``KnotLineage.model_validate_json``.
    """

    #: Deepest nesting rewritten before a value is replaced by its descriptor.
    #: Bounds the work on pathological inputs and keeps the encoders well inside
    #: the interpreter's recursion limit.
    max_depth: ClassVar[int] = 64
    #: Widest ``int`` written as a number. ``model_validate_json`` refuses a
    #: JSON number past ~4300 digits (~14 280 bits), which would make the row
    #: unreadable, so wider ones are described instead.
    max_int_bits: ClassVar[int] = 14_000
    #: Open-field names per model class, computed once per class.
    _open_fields: ClassVar[dict[type[BaseModel], frozenset[str]]] = {}
    #: A JSON NUL escape not itself escaped: an even run of backslashes, then ``\u0000``.
    _nul_escape: ClassVar[re.Pattern[str]] = re.compile(r"(?<!\\)((?:\\\\)*)\\u0000")
    #: Key types pydantic writes as JSON object keys itself.
    _key_types: ClassVar[tuple[type, ...]] = (
        str,
        int,
        float,
        type(None),
        Enum,
        tuple,
        date,
        time,
        timedelta,
        UUID,
        Decimal,
        PurePath,
    )

    @staticmethod
    def dumps(record: BaseModel) -> str:
        """Return ``record`` as the JSON text a history backend stores.

        Args:
            record: A ``RunResult`` or ``KnotLineage`` (any pydantic model).

        Returns:
            Strict UTF-8 JSON, readable by ``model_validate_json`` on
            ``record``'s class.
        """
        try:
            text = RunRecordJson._sanitize_model(record, set(), 0).model_dump_json(
                warnings=False, fallback=RunRecordJson._descriptor
            )
        except Exception:  # pydantic could not write it; take the walk instead
            text = RunRecordJson._dumps_walked(record)
        return RunRecordJson._escape_nul(text)

    @staticmethod
    def dumps_all(records: typing.Sequence[BaseModel]) -> list[str]:
        """:meth:`dumps` for each of ``records``, in order."""
        return [RunRecordJson.dumps(record) for record in records]

    @staticmethod
    async def dumps_off_loop(records: typing.Sequence[BaseModel]) -> list[str]:
        """:meth:`dumps_all` in a worker thread.

        A run's records can be large (a million-row output is hundreds of
        milliseconds to encode), and an async backend that encoded them inline
        would stall every other task on the event loop for that long. The run
        is finished by the time it is recorded, so nothing mutates the values
        while the worker reads them.
        """
        return await asyncio.to_thread(RunRecordJson.dumps_all, records)

    @staticmethod
    def encode(value: Any) -> Any:
        """Return ``value`` as JSON-ready primitives — the degraded path's rules.

        Args:
            value: Any Python value.

        Returns:
            A structure of ``dict``/``list``/``str``/``int``/``float``/``bool``/
            ``None`` that ``json.dumps(..., allow_nan=False)`` accepts.
        """
        return RunRecordJson._walk(value, frozenset(), 0)

    # ------------------------------------------------------------ pydantic path

    @staticmethod
    def _sanitize_model(model: BaseModel, active: set[int], depth: int) -> BaseModel:
        """Return ``model``, or a copy whose open fields hold rewritten values."""
        if depth > RunRecordJson.max_depth or id(model) in active:
            return model
        active.add(id(model))
        try:
            return RunRecordJson._sanitize_fields(model, active, depth)
        finally:
            active.discard(id(model))

    @staticmethod
    def _sanitize_fields(model: BaseModel, active: set[int], depth: int) -> BaseModel:
        """:meth:`_sanitize_model`'s work, for a caller that already guards ``model``."""
        open_fields = RunRecordJson._open_field_names(type(model))
        updates: dict[str, Any] = {}
        for name, field in type(model).model_fields.items():
            if field.exclude:
                continue
            value = model.__dict__.get(name)
            if name in open_fields:
                rewritten = RunRecordJson._sanitize_any(value, active, depth + 1)
            else:
                rewritten = RunRecordJson._sanitize_closed(value, active, depth + 1)
            if rewritten is not value:
                updates[name] = rewritten
        return model.model_copy(update=updates) if updates else model

    @staticmethod
    def _sanitize_closed(value: object, active: set[int], depth: int) -> object:
        """In a typed field, rewrite only the open fields of nested models."""
        if isinstance(value, BaseModel):
            return RunRecordJson._sanitize_model(value, active, depth)
        if not (ShapeGuard.is_list_or_tuple(value) or ShapeGuard.is_dict(value)):
            return value
        if depth > RunRecordJson.max_depth or id(value) in active:
            return value
        active.add(id(value))
        try:
            rewritten: object
            if ShapeGuard.is_dict(value):
                mapped = {
                    key: RunRecordJson._sanitize_closed(item, active, depth + 1)
                    for key, item in value.items()
                }
                unchanged = all(mapped[key] is item for key, item in value.items())
                rewritten = mapped
            else:
                items = [RunRecordJson._sanitize_closed(item, active, depth + 1) for item in value]
                unchanged = all(new is old for new, old in zip(items, value, strict=True))
                rewritten = items
        finally:
            active.discard(id(value))
        return value if unchanged else rewritten

    @staticmethod
    def _is_plain(value: object) -> bool:
        """A scalar pydantic writes correctly as it stands (the hot path)."""
        kind = type(value)
        if kind is float or kind is bool or value is None:
            return True
        if kind is str:
            return isinstance(value, str) and value.isascii()
        if kind is int:
            return isinstance(value, int) and value.bit_length() <= RunRecordJson.max_int_bits
        return False

    @staticmethod
    def _sanitize_any(value: object, active: set[int], depth: int) -> object:
        """Rewrite a value from an open field so pydantic writes it as the table says."""
        if RunRecordJson._is_plain(value):
            return value
        if depth > RunRecordJson.max_depth or id(value) in active:
            return RunRecordJson._descriptor(value)
        active.add(id(value))
        try:
            return RunRecordJson._sanitize_by_type(value, active, depth)
        except Exception:  # record_run must never raise; describe instead
            return RunRecordJson._descriptor(value)
        finally:
            active.discard(id(value))

    @staticmethod
    def _sanitize_by_type(value: object, active: set[int], depth: int) -> object:
        """The non-scalar rules of :meth:`_sanitize_any`."""
        # Exact builtin containers first: they cannot be opaque values, and the
        # isinstance chain below is the cost of a row-per-dict output.
        kind = type(value)
        if kind is dict and ShapeGuard.is_dict(value):
            return RunRecordJson._sanitize_mapping(value, active, depth)
        if (kind is list or kind is tuple) and ShapeGuard.is_list_or_tuple(value):
            return RunRecordJson._sanitize_items(value, active, depth)
        if isinstance(value, PirnOpaqueValue):
            return {
                "__pirn_audit__": RunRecordJson._qualified_name(value),
                "view": RunRecordJson._sanitize_any(value._pirn_audit_dict(), active, depth + 1),  # pyright: ignore[reportPrivateUsage]  # the audit view is the opaque value's documented serialisation hook
            }
        if isinstance(value, Enum | bool | float):
            return value
        if isinstance(value, int):
            return RunRecordJson._checked_int(value)
        if isinstance(value, str):
            return RunRecordJson._checked_str(value)
        if isinstance(value, memoryview):
            return RunRecordJson._bytes(value.tobytes())
        if isinstance(value, bytes | bytearray):
            return RunRecordJson._bytes(bytes(value))
        if isinstance(value, BaseModel):
            return RunRecordJson._sanitize_fields(value, active, depth)
        if isinstance(value, PurePath):
            return str(value)  # pydantic writes a Path as its str, but not every PurePath
        if RunRecordJson._is_numpy_scalar(value):
            return RunRecordJson._sanitize_any(RunRecordJson._numpy_item(value), active, depth + 1)
        if ShapeGuard.is_mapping(value):
            return RunRecordJson._sanitize_mapping(value, active, depth)
        if ShapeGuard.is_list_or_tuple(value) or ShapeGuard.is_abstract_set(value):
            return RunRecordJson._sanitize_items(value, active, depth)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            fields: dict[str, object] = {
                field.name: getattr(value, field.name) for field in dataclasses.fields(value)
            }
            rewritten = {
                name: RunRecordJson._sanitize_any(item, active, depth + 1)
                for name, item in fields.items()
            }
            if all(rewritten[name] is item for name, item in fields.items()):
                return value
            return rewritten
        # A type pydantic knows (datetime, timedelta, Decimal, UUID, a path, ...)
        # is written by pydantic; an unknown one reaches the descriptor fallback.
        return value

    @staticmethod
    def _sanitize_items(value: typing.Collection[object], active: set[int], depth: int) -> object:
        """Rewrite a list, tuple or set; the same object when nothing changes."""
        exact = RunRecordJson._is_exact(value, list, tuple)
        if exact and RunRecordJson._all_plain(value):
            return value
        plain = RunRecordJson._is_plain
        plain_dict = RunRecordJson._plain_dict
        items: list[object] = []
        changed = not exact
        for item in value:
            if plain(item) or (
                RunRecordJson._is_exact(item, dict)
                and ShapeGuard.is_dict(item)
                and plain_dict(item)
            ):
                items.append(item)
                continue
            rewritten = RunRecordJson._sanitize_any(item, active, depth + 1)
            changed = changed or rewritten is not item
            items.append(rewritten)
        return items if changed else value

    @staticmethod
    def _plain_dict(value: typing.Mapping[object, object]) -> bool:
        """Whether a mapping has only ASCII ``str`` keys and :meth:`_is_plain` values."""
        max_bits = RunRecordJson.max_int_bits
        for key, item in value.items():
            if type(key) is not str or not (isinstance(key, str) and key.isascii()):
                return False
            kind = type(item)
            if kind is float or kind is bool or item is None:
                continue
            if kind is str:
                if not (isinstance(item, str) and item.isascii()):
                    return False
            elif kind is int:
                if not (isinstance(item, int) and item.bit_length() <= max_bits):
                    return False
            else:
                return False
        return True

    @staticmethod
    def _all_plain(items: typing.Iterable[object]) -> bool:
        """:meth:`_is_plain` for every item, inlined: this loop is the hot path."""
        max_bits = RunRecordJson.max_int_bits
        for item in items:
            kind = type(item)
            if kind is float or kind is bool or item is None:
                continue
            if kind is str:
                if not (isinstance(item, str) and item.isascii()):
                    return False
            elif kind is int:
                if not (isinstance(item, int) and item.bit_length() <= max_bits):
                    return False
            else:
                return False
        return True

    @staticmethod
    def _sanitize_mapping(
        value: typing.Mapping[object, object], active: set[int], depth: int
    ) -> object:
        """Rewrite a mapping's keys and values; the same object when nothing changes."""
        exact = RunRecordJson._is_exact(value, dict)
        if exact and RunRecordJson._plain_dict(value):
            return value
        plain = RunRecordJson._is_plain
        rewritten: dict[object, object] = {}
        changed = not exact
        for key, item in value.items():
            new_key = RunRecordJson._sanitize_key(key)
            new_item = item if plain(item) else RunRecordJson._sanitize_any(item, active, depth + 1)
            changed = changed or new_key is not key or new_item is not item
            rewritten[new_key] = new_item
        return rewritten if changed else value

    @staticmethod
    def _sanitize_key(key: object) -> object:
        """Leave a key pydantic writes itself; name the type of any other."""
        if isinstance(key, str):
            return RunRecordJson._checked_str(key)
        if isinstance(key, RunRecordJson._key_types):
            return key
        return f"<{RunRecordJson._qualified_name(key)}>"

    @staticmethod
    def _open_field_names(model_class: type[BaseModel]) -> frozenset[str]:
        """Names of ``model_class``'s fields whose annotation admits arbitrary values."""
        cached = RunRecordJson._open_fields.get(model_class)
        if cached is None:
            cached = frozenset(
                name
                for name, field in model_class.model_fields.items()
                if RunRecordJson._is_open(field.annotation, 0)
            )
            RunRecordJson._open_fields[model_class] = cached
        return cached

    @staticmethod
    def _is_open(annotation: object, depth: int) -> bool:
        """Whether a value of this annotation may hold something pydantic would
        infer: ``Any``, ``object``, a ``TypeVar`` or a plain dataclass, anywhere
        in the annotation."""
        if depth > RunRecordJson.max_depth:
            return True
        if annotation is Any or annotation is object or isinstance(annotation, TypeVar):
            return True
        if (
            isinstance(annotation, type)
            and dataclasses.is_dataclass(annotation)
            and not issubclass(annotation, PirnOpaqueValue)
        ):
            return True
        return any(RunRecordJson._is_open(arg, depth + 1) for arg in typing.get_args(annotation))

    # ------------------------------------------------------------- walk path

    @staticmethod
    def _dumps_walked(record: BaseModel) -> str:
        """Encode ``record`` without pydantic's serialiser; empty what still fails."""
        walked = RunRecordJson._walk(record, frozenset(), 0)
        try:
            return RunRecordJson._json_text(walked)
        except Exception:  # keep every field that can be written
            if not ShapeGuard.is_str_keyed_dict(walked):
                return RunRecordJson._json_text(RunRecordJson._descriptor(record))
            kept: dict[str, object] = {}
            for name, item in walked.items():
                try:
                    RunRecordJson._json_text(item)
                    kept[name] = item
                except Exception:  # an unwritable field is emptied, not fatal
                    kept[name] = {} if ShapeGuard.is_dict(item) else None
            return RunRecordJson._json_text(kept)

    @staticmethod
    def _json_text(value: object) -> str:
        """Compact, strict, UTF-8 JSON — pydantic's own output format."""
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    @staticmethod
    def _walk(value: Any, active: frozenset[int], depth: int) -> Any:
        """Encode one value to primitives; ``active`` holds the enclosing containers."""
        if depth > RunRecordJson.max_depth or id(value) in active:
            return RunRecordJson._descriptor(value)
        try:
            return RunRecordJson._walk_by_type(value, active | {id(value)}, depth)
        except Exception:  # record_run must never raise; describe instead
            return RunRecordJson._descriptor(value)

    @staticmethod
    def _walk_by_type(value: Any, inner: frozenset[int], depth: int) -> Any:
        """Apply the walk's rules to ``value``: the class table, to primitives."""
        if isinstance(value, PirnOpaqueValue):
            return {
                "__pirn_audit__": RunRecordJson._qualified_name(value),
                "view": RunRecordJson._walk(value._pirn_audit_dict(), inner, depth + 1),  # pyright: ignore[reportPrivateUsage]  # the audit view is the opaque value's documented serialisation hook
            }
        if isinstance(value, Enum):
            return RunRecordJson._walk(value.value, inner, depth + 1)
        if value is None or isinstance(value, bool):
            return value
        if isinstance(value, int):
            return RunRecordJson._checked_int(value)
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if isinstance(value, str):
            return RunRecordJson._checked_str(value)
        if isinstance(value, memoryview):
            return RunRecordJson._bytes(value.tobytes())
        if isinstance(value, bytes | bytearray):
            return RunRecordJson._bytes(bytes(value))
        if isinstance(value, BaseModel):
            return RunRecordJson._walk_model(value, inner, depth)
        if RunRecordJson._is_numpy_scalar(value):
            return RunRecordJson._walk(RunRecordJson._numpy_item(value), inner, depth + 1)
        if isinstance(value, RunOutputs):
            # Hashes only, exactly as its pydantic serialiser writes it; walking
            # it as a mapping would read every value back from the store.
            return RunOutputs._persisted(value)  # pyright: ignore[reportPrivateUsage]  # the persisted form is defined once, on RunOutputs
        if ShapeGuard.is_mapping(value):
            return {
                RunRecordJson._walk_key(key): RunRecordJson._walk(item, inner, depth + 1)
                for key, item in value.items()
            }
        if ShapeGuard.is_list_or_tuple(value) or ShapeGuard.is_abstract_set(value):
            return [RunRecordJson._walk(item, inner, depth + 1) for item in value]
        if isinstance(value, date | time | timedelta | UUID | Decimal | PurePath):
            return pydantic_core.to_jsonable_python(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {
                field.name: RunRecordJson._walk(getattr(value, field.name), inner, depth + 1)
                for field in dataclasses.fields(value)
            }
        return RunRecordJson._descriptor(value)

    @staticmethod
    def _walk_model(model: BaseModel, inner: frozenset[int], depth: int) -> dict[str, Any]:
        """A model's written fields and computed fields, under their written names."""
        model_class = type(model)
        by_alias = bool(model_class.model_config.get("serialize_by_alias", False))
        walked: dict[str, Any] = {}
        for name, field in model_class.model_fields.items():
            if field.exclude:
                continue
            key = (field.serialization_alias or field.alias or name) if by_alias else name
            walked[key] = RunRecordJson._walk(model.__dict__.get(name), inner, depth + 1)
        for name, computed in model_class.model_computed_fields.items():
            key = (computed.alias or name) if by_alias else name
            walked[key] = RunRecordJson._walk(getattr(model, name), inner, depth + 1)
        return walked

    @staticmethod
    def _walk_key(key: object) -> str:
        """Write a key as pydantic writes it; name the type of one it cannot."""
        if isinstance(key, str):
            return RunRecordJson._checked_str(key)
        try:
            written = json.loads(pydantic_core.to_json({key: None}))
        except Exception:  # pydantic has no key form for it
            return f"<{RunRecordJson._qualified_name(key)}>"
        if ShapeGuard.is_str_keyed_dict(written):
            for text in written:
                return RunRecordJson._checked_str(text)
        return f"<{RunRecordJson._qualified_name(key)}>"

    # --------------------------------------------------------------- shared

    @staticmethod
    def _bytes(raw: bytes) -> dict[str, str]:
        """The base64 form of a bytes value."""
        return {"__bytes_b64__": base64.b64encode(raw).decode("ascii")}

    @staticmethod
    def _is_exact(value: object, *kinds: type) -> bool:
        """``type(value)`` is one of ``kinds`` exactly — no subclass, no narrowing."""
        return type(value) in kinds

    @staticmethod
    def _checked_int(value: int) -> object:
        """``value``, or a descriptor when it is too wide to read back."""
        if value.bit_length() <= RunRecordJson.max_int_bits:
            return value
        return {"__pirn_value__": "builtins.int", "bits": value.bit_length()}

    @staticmethod
    def _checked_str(value: str) -> str:
        """``value``, with any code point UTF-8 cannot encode backslash-escaped."""
        if value.isascii():
            return value
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return value.encode("utf-8", "backslashreplace").decode("utf-8")
        return value

    @staticmethod
    def _escape_nul(text: str) -> str:
        """Write every JSON NUL escape as the literal six characters ``\\u0000``."""
        if "\\u0000" not in text:
            return text
        return RunRecordJson._nul_escape.sub(r"\1\\\\u0000", text)

    @staticmethod
    def _is_numpy_scalar(value: object) -> bool:
        """Whether ``value`` is a numpy scalar (``np.int64``, ``np.bool_``, ...)."""
        return type(value).__module__ == "numpy" and getattr(value, "ndim", None) == 0

    @staticmethod
    def _numpy_item(value: object) -> object:
        """The Python scalar a numpy scalar holds (``np.int64(3).item() == 3``)."""
        item: object = getattr(value, "item")()  # noqa: B009 — numpy is not a pirn-core dependency, so its type cannot be named here
        return item

    @staticmethod
    def _descriptor(value: object) -> dict[str, Any]:
        """Describe ``value`` by type, and by ``shape``/``dtype`` when it has them.

        Never includes the value itself, and never raises.
        """
        described: dict[str, Any] = {"__pirn_value__": RunRecordJson._qualified_name(value)}
        try:
            shape: object = getattr(value, "shape", None)
            if ShapeGuard.is_tuple(shape) and all(isinstance(n, int) for n in shape):
                described["shape"] = [n for n in shape if isinstance(n, int)]
            dtype = getattr(value, "dtype", None)
            if dtype is not None:
                described["dtype"] = str(dtype)
        except Exception:  # a failing shape/dtype probe only drops that detail
            pass
        return described

    @staticmethod
    def _qualified_name(value: object) -> str:
        """Return ``module.qualname`` of ``value``'s type."""
        kind = type(value)
        return f"{kind.__module__}.{kind.__qualname__}"
