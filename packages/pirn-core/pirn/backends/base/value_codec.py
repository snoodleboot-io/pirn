"""``ValueCodec`` — how a serialising ``DataStore`` turns a value into bytes and back."""

from __future__ import annotations

import logging
from typing import Any, ClassVar

from pirn.core.optional_dependency import OptionalDependency
from pirn.core.transport.serializers.pickle_serializer import PickleSerializer
from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer_registry import SerializerRegistry


class ValueCodec:
    """Encode values in their native format where one is exact, else cloudpickle.

    Large intermediates are overwhelmingly numpy arrays and dataframes, and
    each has a native binary format: ``.npy`` for an array, Arrow IPC for a
    ``pyarrow.Table``, a ``polars.DataFrame`` or a ``pandas.DataFrame``.  The
    codec writes those through
    :meth:`SerializerRegistry.native() <pirn.core.transport.serializers.serializer_registry.SerializerRegistry.native>`
    (PIR-885).  The formats are compact, fast, readable outside Python, and —
    unlike pickle — reading one never executes code.

    Everything else, and any value a native serialiser refuses (an object
    array, a pandas frame that would not round-trip exactly), is cloudpickled
    as before.  A native value must come back *exactly* — dtype, shape, index,
    column labels and dtypes — because a replay serves it in place of the
    original and the next knot's input hash must still match the recording.

    Wire format
    -----------
    A native encoding is ``magic + u16 type-name length + type name + body``,
    where the type name is the value's fully qualified class name and selects
    the serialiser on read.  A cloudpickle encoding is the bare pickle stream.
    The two cannot be confused: a pickle of protocol 2 or later — cloudpickle
    never writes an earlier one — starts with the ``PROTO`` opcode ``0x80``,
    and the magic starts with ``P``.  So a value written before native formats
    existed still reads back.

    Signing is the store's job and wraps the whole encoding, header included,
    so a tampered type name fails verification like any other tampered byte.
    """

    _magic: ClassVar[bytes] = b"PIRNV\x01"
    _log: ClassVar[logging.Logger] = logging.getLogger(__name__)
    # Columnar library -> (extra, distribution) that installs it.
    _library_extras: ClassVar[dict[str, tuple[str, str]]] = {
        "pyarrow": ("arrow", "pirn-core"),
        "polars": ("polars", "pirn-data"),
        "pandas": ("data", "pirn-data"),
    }

    def __init__(self) -> None:
        self._libraries: frozenset[str] = SerializerRegistry.native_libraries()
        self._registry: SerializerRegistry = SerializerRegistry.native()

    def encode(self, value: Any) -> bytes:
        """Serialise *value*, natively if a serialiser handles it exactly.

        Args:
            value: Any value a knot produced.

        Returns:
            The encoded bytes, unsigned.
        """
        serialiser = self._current_registry().get(value)
        if not isinstance(serialiser, PickleSerializer):
            try:
                parts = serialiser.serialise_parts(value)
            except SerialiserError as refused:
                # Not an error: the native format cannot hold this particular
                # value exactly, and pickle can.
                ValueCodec._log.debug("storing %s with pickle: %s", type(value).__name__, refused)
            else:
                name = f"{type(value).__module__}.{type(value).__qualname__}".encode()
                # One join, one copy of the body: the parts may view the
                # value's own memory.
                return b"".join((ValueCodec._magic, len(name).to_bytes(2, "big"), name, *parts))
        import cloudpickle

        return cloudpickle.dumps(value)

    def decode(self, payload: bytes) -> Any:
        """Rebuild a value from bytes :meth:`encode` produced (already verified).

        Args:
            payload: The encoded bytes, with any signature already stripped.

        Returns:
            The value.

        Raises:
            ImportError: If the payload names a native format whose library
                is not installed here.
            SerialiserError: If no serialiser is registered for the stored
                type, or its body does not decode.
        """
        if not payload.startswith(ValueCodec._magic):
            import cloudpickle

            return cloudpickle.loads(payload)
        start = len(ValueCodec._magic)
        length = int.from_bytes(payload[start : start + 2], "big")
        type_name = payload[start + 2 : start + 2 + length].decode()
        # A view, not a slice: slicing would copy the whole body once more.
        body = memoryview(payload)[start + 2 + length :]
        self._load_library(type_name)
        try:
            serialiser = self._current_registry().get_by_type_name(type_name)
        except SerialiserError as missing:
            raise SerialiserError(
                f"ValueCodec: the value was stored natively as {type_name!r}, but no "
                "serialiser for that type is available in this process"
            ) from missing
        return serialiser.deserialise_buffer(body, type_name)

    def _current_registry(self) -> SerializerRegistry:
        """The native registry, rebuilt if a columnar library was loaded since."""
        loaded = SerializerRegistry.native_libraries()
        if loaded != self._libraries:
            self._libraries = loaded
            self._registry = SerializerRegistry.native()
        return self._registry

    @staticmethod
    def _load_library(type_name: str) -> None:
        """Import the columnar library a stored type belongs to, if it is one.

        A reading process may not have imported pandas (say) yet; the registry
        only covers loaded libraries, so load the one the header names.  Only
        the known columnar libraries are imported — the header is never a way
        to import an arbitrary module.

        Raises:
            ImportError: If that library is not installed; the message names
                the extra that installs it.
        """
        top = type_name.split(".", 1)[0]
        source = ValueCodec._library_extras.get(top)
        if source is not None:
            extra, package = source
            OptionalDependency.require(top, extra=extra, package=package)
