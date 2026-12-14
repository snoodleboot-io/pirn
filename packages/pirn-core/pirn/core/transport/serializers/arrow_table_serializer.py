"""``ArrowTableSerializer`` — ``pyarrow.Table`` values as an Arrow IPC stream.

The IPC stream is Arrow's own wire format: the schema, its metadata and every
column's type travel with the data, so a table comes back exactly as it went in
and is read without unpickling anything.

Registered by :meth:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry.native`
when ``pyarrow`` is loaded.
"""

from __future__ import annotations

from typing import Any

from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer import Serializer


class ArrowTableSerializer(Serializer):
    """Serialise a ``pyarrow.Table`` as an uncompressed Arrow IPC stream."""

    def serialise(self, value: Any) -> bytes:
        pa = OptionalDependency.require("pyarrow", extra="arrow")
        ipc = OptionalDependency.require("pyarrow.ipc", extra="arrow")
        try:
            sink = pa.BufferOutputStream()
            with ipc.new_stream(sink, value.schema) as writer:
                writer.write_table(value)
            payload: bytes = sink.getvalue().to_pybytes()
        except Exception as exc:
            raise SerialiserError(f"ArrowTableSerializer: cannot serialise table: {exc}") from exc
        return payload

    def deserialise(self, data: bytes, type_name: str) -> Any:
        return self.deserialise_buffer(memoryview(data), type_name)

    def deserialise_buffer(self, data: memoryview, type_name: str) -> Any:
        """Read the stream in place: the table's columns reference *data*, uncopied."""
        pa = OptionalDependency.require("pyarrow", extra="arrow")
        ipc = OptionalDependency.require("pyarrow.ipc", extra="arrow")
        try:
            return ipc.open_stream(pa.py_buffer(data)).read_all()
        except Exception as exc:
            raise SerialiserError(f"ArrowTableSerializer: cannot deserialise table: {exc}") from exc

    def can_handle(self, value: Any) -> bool:
        """Accept exactly ``pyarrow.Table``; a subclass would come back as its base."""
        try:
            pa = OptionalDependency.require("pyarrow", extra="arrow")
        except ImportError:
            return False
        return type(value) is pa.Table
