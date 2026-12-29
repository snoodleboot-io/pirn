"""``PickleSerializer`` — fallback serialiser using Python's pickle protocol.

Used for any value type not covered by a more specific serialiser.
Pickle handles arbitrary Python objects but produces non-portable bytes
(Python version and class path sensitive). Register more specific
serialisers (numpy, arrow, etc.) for types that cross process or
language boundaries.
"""

from __future__ import annotations

import pickle
from typing import Any, ClassVar

from pirn.core.transport.serializers.serialiser_error import SerialiserError
from pirn.core.transport.serializers.serializer import Serializer


class PickleSerializer(Serializer):
    """Serialise any Python value via ``pickle`` (protocol 5).

    :meth:`deserialise` runs ``pickle.loads``, which executes code chosen by
    whoever wrote the bytes.  Call it only on bytes this process wrote or
    whose HMAC it has verified; the transports reach it only through
    :class:`~pirn.core.transport.transport_envelope.TransportEnvelope`, which
    checks the signature first.
    """

    format_name: ClassVar[str] = "pickle"
    """Name a writer records for pickled bytes (:meth:`SerializerRegistry.select`)."""

    def serialise(self, value: Any) -> bytes:
        try:
            return pickle.dumps(value, protocol=5)
        except Exception as exc:
            raise SerialiserError(
                f"PickleSerializer: cannot serialise {type(value).__name__}: {exc}"
            ) from exc

    def deserialise(self, data: bytes, type_name: str) -> Any:
        try:
            return pickle.loads(data)
        except Exception as exc:
            raise SerialiserError(
                f"PickleSerializer: cannot deserialise {type_name}: {exc}"
            ) from exc

    def can_handle(self, value: Any) -> bool:
        return True
