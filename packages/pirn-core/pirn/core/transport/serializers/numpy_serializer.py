"""``NumpySerializer`` — efficient numpy array serialisation in the ``.npy`` format.

Uses the ``.npy`` format (numpy's native binary format) which preserves
dtype, shape, and Fortran/C order. Significantly more compact and faster
than pickle for large arrays.

Only registered by :class:`~pirn.core.transport.serializers.serializer_registry.SerializerRegistry`
when ``numpy`` is importable.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from typing import Any

from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer import Serializer


class NumpySerializer(Serializer):
    """Serialise ``numpy.ndarray`` values using the ``.npy`` binary format."""

    def serialise(self, value: Any) -> bytes:
        """Write ``value`` as ``.npy`` bytes, byte-for-byte what ``numpy.save`` writes."""
        return b"".join(self.serialise_parts(value))

    def serialise_parts(self, value: Any) -> Sequence[bytes | memoryview]:
        """Return the ``.npy`` header and a view of the array's own memory.

        ``numpy.save`` on an in-memory buffer streams the data through it and
        then copies the buffer out.  Returning the header and the array's data
        as a view leaves exactly one copy to whoever joins them.
        """
        try:
            import numpy as np

            fields = np.lib.format.header_data_from_array_1_0(value)
            header = io.BytesIO()
            try:
                np.lib.format.write_array_header_1_0(header, fields)
            except ValueError:
                # The header outgrew version 1.0's 64 KiB limit.
                header = io.BytesIO()
                np.lib.format.write_array_header_2_0(header, fields)
            # A Fortran-ordered array's data is its transpose's C-order data.
            source = np.ascontiguousarray(value.T if fields["fortran_order"] else value)
            try:
                body: bytes | memoryview = memoryview(source).cast("B")
            except (TypeError, ValueError):
                # Some dtypes (datetime64, timedelta64) export no buffer.
                body = source.tobytes()
            return (header.getvalue(), body)
        except Exception as exc:
            raise SerialiserError(
                f"NumpySerializer: cannot serialise array of dtype "
                f"{getattr(value, 'dtype', '?')} shape {getattr(value, 'shape', '?')}: {exc}"
            ) from exc

    def deserialise(self, data: bytes, type_name: str) -> Any:
        return self.deserialise_buffer(memoryview(data), type_name)

    def deserialise_buffer(self, data: memoryview, type_name: str) -> Any:
        """Read a ``.npy`` payload with a single copy of the array data.

        Only the header is copied out to be parsed; the data is viewed in
        place with ``frombuffer`` and copied once, so the array owns writable
        memory exactly as ``numpy.load`` would give it.  An object dtype is
        refused outright — ``.npy`` holds one only as a pickle, which this
        serialiser never writes and never reads.
        """
        try:
            import numpy as np

            # Magic (6) + version (2) + header length (2 in v1, 4 in v2/v3).
            length_size = 2 if data[6] == 1 else 4
            header_length = int.from_bytes(data[8 : 8 + length_size], "little")
            header = io.BytesIO(data[: 8 + length_size + header_length].tobytes())
            version = np.lib.format.read_magic(header)
            if version == (1, 0):
                shape, fortran, dtype = np.lib.format.read_array_header_1_0(header)
            else:
                shape, fortran, dtype = np.lib.format.read_array_header_2_0(header)
            if dtype.hasobject:
                raise SerialiserError("NumpySerializer: refusing an object-dtype .npy payload")
            count = 1
            for extent in shape:
                count *= int(extent)
            flat = np.frombuffer(data, dtype=dtype, count=count, offset=header.tell())
            return flat.reshape(shape, order="F" if fortran else "C").copy(order="K")
        except SerialiserError:
            raise
        except Exception as exc:
            raise SerialiserError(
                f"NumpySerializer: cannot deserialise numpy array: {exc}"
            ) from exc

    def can_handle(self, value: Any) -> bool:
        """Accept a plain ``ndarray`` whose dtype ``.npy`` can hold without pickle.

        A subclass (``numpy.matrix``, a masked array) is refused because
        ``numpy.load`` would hand back a base ``ndarray``, and an object dtype
        is refused because ``numpy.save(allow_pickle=False)`` cannot write it.
        Both fall through to pickle, which round-trips them exactly.
        """
        try:
            import numpy as np

            return type(value) is np.ndarray and not value.dtype.hasobject
        except ImportError:
            return False
