"""``PolarsFrameSerializer`` — ``polars.DataFrame`` values as Arrow IPC.

Polars writes its own Arrow IPC file, which carries every polars dtype —
categoricals, enums, nested lists and structs — so a frame comes back with the
same schema and values, and without unpickling anything.  An ``Object`` column
has no Arrow form; writing one raises, and the caller falls back to pickle.

Registered by :meth:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry.native`
when ``polars`` is loaded.
"""

from __future__ import annotations

import io
from typing import Any

from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer import Serializer


class PolarsFrameSerializer(Serializer):
    """Serialise a ``polars.DataFrame`` as an uncompressed Arrow IPC file."""

    def serialise(self, value: Any) -> bytes:
        try:
            buf = io.BytesIO()
            value.write_ipc(buf, compression="uncompressed")
        except Exception as exc:
            raise SerialiserError(f"PolarsFrameSerializer: cannot serialise frame: {exc}") from exc
        return buf.getvalue()

    def deserialise(self, data: bytes, type_name: str) -> Any:
        pl = OptionalDependency.require("polars", extra="polars", package="pirn-data")
        try:
            return pl.read_ipc(io.BytesIO(data))
        except Exception as exc:
            raise SerialiserError(
                f"PolarsFrameSerializer: cannot deserialise frame: {exc}"
            ) from exc

    def can_handle(self, value: Any) -> bool:
        """Accept exactly ``polars.DataFrame``; a subclass would come back as its base."""
        try:
            pl = OptionalDependency.require("polars", extra="polars", package="pirn-data")
        except ImportError:
            return False
        return type(value) is pl.DataFrame
