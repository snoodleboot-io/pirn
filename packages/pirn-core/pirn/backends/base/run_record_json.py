"""RunRecordJson — the JSON every ``RunHistory`` backend writes for a record."""

from __future__ import annotations

import base64
import dataclasses
import json
import math
from datetime import date, time
from decimal import Decimal
from enum import Enum
from pathlib import PurePath
from typing import Any, ClassVar
from uuid import UUID

from pydantic import BaseModel

from pirn.core.pirn_opaque_value import PirnOpaqueValue
from pirn.core.shape_guard import ShapeGuard


class RunRecordJson:
    """Encode a ``RunResult`` or ``KnotLineage`` as the JSON a history stores.

    A persistent ``RunHistory`` keeps an **audit view** of a run, not the run's
    values. ``RunResult.outputs`` holds whatever the knots returned, and many of
    those values have no JSON form at all: a ``Payload`` around live state, a
    numpy array, bytes that are not UTF-8. The typed value is not lost, because
    the engine ``put``s every ``Ok`` value into the ``DataStore`` under its
    content hash before the run is recorded, and ``KnotLineage.output_hash``
    names it. Replay reads it back from there (``ReplaySession``) and never from
    ``outputs``. So this encoder's job is to describe each value faithfully
    enough to audit, and to **never raise**: an exception in ``record_run``
    arrives after all the work is done, and it would lose the run's lineage.

    Every backend (SQLite, DuckDB, Postgres, and ``InMemoryHistory`` with
    ``round_trip=True``) writes this one form, so a run reads back the same on
    all of them. The result parses with ``RunResult.model_validate_json`` /
    ``KnotLineage.model_validate_json``.

    Each value is encoded by the first rule that matches:

    ============================  ===================================================
    Value                         Encoded as
    ============================  ===================================================
    ``PirnOpaqueValue``           ``{"__pirn_audit__": "<module.qualname>",
                                  "view": <_pirn_audit_dict(), encoded>}``
    ``Enum``                      its ``value``, encoded
    ``None``/``bool``/``int``/    itself
    ``str``
    ``float``                     itself; ``null`` when NaN or infinite (strict JSON,
                                  which Postgres ``JSONB`` requires)
    ``bytes``/``bytearray``/      ``{"__bytes_b64__": "<base64>"}``
    ``memoryview``
    pydantic ``BaseModel``        an object of its fields, each encoded
    ``Mapping``                   an object; non-``str`` keys become ``str(key)``
    ``list``/``tuple``/``set``/   an array, each item encoded
    ``frozenset``
    ``date``/``datetime``/        ``isoformat()``
    ``time``
    ``UUID``/``Decimal``/path     ``str(value)``
    dataclass instance            an object of its fields, each encoded
    anything else                 ``{"__pirn_value__": "<module.qualname>"}``, plus
                                  ``shape`` and ``dtype`` when the value exposes them
                                  (numpy, arrow, torch and the like). The value
                                  itself is never written.
    ============================  ===================================================

    The opaque rule comes first because many opaque values are dataclasses, and
    their own audit view is the description they chose. Pydantic models are
    walked field by field rather than dumped by pydantic, because pydantic's
    inference for a field typed ``Any`` would expand an opaque dataclass field
    by field and fail outright on non-UTF-8 bytes.

    A container met again inside itself, a structure nested deeper than
    :attr:`max_depth`, or a value whose own description raises is written as
    its ``__pirn_value__`` descriptor instead.
    """

    #: Deepest nesting encoded before a value is replaced by its descriptor.
    #: Bounds the work on pathological inputs and keeps ``json.dumps`` well
    #: inside the interpreter's recursion limit.
    max_depth: ClassVar[int] = 64

    @staticmethod
    def dumps(record: BaseModel) -> str:
        """Return ``record`` as the JSON text a history backend stores.

        Args:
            record: A ``RunResult`` or ``KnotLineage`` (any pydantic model).

        Returns:
            Strict JSON (no ``NaN``), readable by ``model_validate_json`` on
            ``record``'s class.
        """
        return json.dumps(RunRecordJson.encode(record), allow_nan=False)

    @staticmethod
    def encode(value: Any) -> Any:
        """Return ``value`` as JSON-ready primitives, following the class rules.

        Args:
            value: Any Python value.

        Returns:
            A structure of ``dict``/``list``/``str``/``int``/``float``/``bool``/
            ``None`` that ``json.dumps(..., allow_nan=False)`` accepts.
        """
        return RunRecordJson._encode(value, frozenset(), 0)

    @staticmethod
    def _encode(value: Any, active: frozenset[int], depth: int) -> Any:
        """Encode one value; ``active`` holds the ids of the enclosing containers."""
        if depth > RunRecordJson.max_depth or id(value) in active:
            return RunRecordJson._descriptor(value)
        try:
            return RunRecordJson._encode_by_type(value, active, depth)
        except Exception:  # record_run must never raise; describe instead
            return RunRecordJson._descriptor(value)

    @staticmethod
    def _encode_by_type(value: Any, active: frozenset[int], depth: int) -> Any:
        """Apply the first matching rule of the class table to ``value``."""
        inner = active | {id(value)}
        if isinstance(value, PirnOpaqueValue):
            return {
                "__pirn_audit__": RunRecordJson._qualified_name(value),
                "view": RunRecordJson._encode(value._pirn_audit_dict(), inner, depth + 1),  # pyright: ignore[reportPrivateUsage]  # the audit view is the opaque value's documented serialisation hook
            }
        if isinstance(value, Enum):
            return RunRecordJson._encode(value.value, inner, depth + 1)
        if value is None or isinstance(value, (bool, int, str)):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if isinstance(value, memoryview):
            return RunRecordJson._encode(value.tobytes(), inner, depth + 1)
        if isinstance(value, (bytes, bytearray)):
            return {"__bytes_b64__": base64.b64encode(value).decode("ascii")}
        if isinstance(value, BaseModel):
            return {name: RunRecordJson._encode(item, inner, depth + 1) for name, item in value}
        if ShapeGuard.is_mapping(value):
            return {
                key if isinstance(key, str) else str(key): RunRecordJson._encode(
                    item, inner, depth + 1
                )
                for key, item in value.items()
            }
        if ShapeGuard.is_list_or_tuple(value) or ShapeGuard.is_abstract_set(value):
            return [RunRecordJson._encode(item, inner, depth + 1) for item in value]
        if isinstance(value, (date, time)):
            return value.isoformat()
        if isinstance(value, (UUID, Decimal, PurePath)):
            return str(value)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            return {
                field.name: RunRecordJson._encode(getattr(value, field.name), inner, depth + 1)
                for field in dataclasses.fields(value)
            }
        return RunRecordJson._descriptor(value)

    @staticmethod
    def _descriptor(value: Any) -> dict[str, Any]:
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
