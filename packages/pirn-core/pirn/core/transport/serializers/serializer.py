"""``Serializer`` — base class for value serialisation within transports."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


class Serializer:
    """Converts Python values to bytes and back.

    Each concrete serialiser handles a specific type or family of types.
    The ``SerializerRegistry`` maps runtime types to the appropriate
    serialiser instance.
    """

    def serialise(self, value: Any) -> bytes:
        """Convert *value* to a byte string.

        Raises
        ------
        SerialiserError
            If *value* cannot be serialised by this serialiser.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement serialise()")

    def deserialise(self, data: bytes, type_name: str) -> Any:
        """Reconstruct a value from *data*.

        Parameters
        ----------
        data:
            Raw bytes produced by a prior call to :meth:`serialise`.
        type_name:
            Fully-qualified class name stored in the
            :class:`~pirn.core.transport.transport_handle.TransportHandle`.

        Raises
        ------
        SerialiserError
            If *data* cannot be deserialised.
        """
        raise NotImplementedError(f"{type(self).__name__} must implement deserialise()")

    def serialise_parts(self, value: Any) -> Sequence[bytes | memoryview]:
        """Serialise *value* as buffers whose concatenation is :meth:`serialise`'s output.

        A caller that frames the bytes — the ``DataStore`` value codec puts a
        header in front — joins the parts with its own in one copy, rather
        than copying a large body once here and again there.  The default is
        the single :meth:`serialise` result; a serialiser that can expose the
        value's own memory overrides it.

        Raises
        ------
        SerialiserError
            If *value* cannot be serialised by this serialiser.
        """
        return (self.serialise(value),)

    def deserialise_buffer(self, data: memoryview, type_name: str) -> Any:
        """Reconstruct a value from a view of bytes :meth:`serialise` produced.

        The counterpart of :meth:`serialise_parts`: a caller holding a framed
        payload passes a view of the body instead of slicing it into a new
        ``bytes``.  The default makes that copy and calls :meth:`deserialise`;
        a serialiser that can read straight from a buffer overrides it.

        Raises
        ------
        SerialiserError
            If *data* cannot be deserialised.
        """
        return self.deserialise(data.tobytes(), type_name)

    def can_handle(self, value: Any) -> bool:
        """Return True if this serialiser can serialise *value*."""
        raise NotImplementedError(f"{type(self).__name__} must implement can_handle()")
