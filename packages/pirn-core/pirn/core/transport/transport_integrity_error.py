"""``TransportIntegrityError`` — a transport refused to deserialise bytes it could not trust."""

from __future__ import annotations

from pirn.core.transport.transport_error import TransportError
from pirn.exceptions.data_integrity_error import DataIntegrityError


class TransportIntegrityError(TransportError, DataIntegrityError):
    """Raised before deserialisation when a transport payload fails verification.

    The payload was unsigned where a signature is required, its HMAC did not
    match, or its signed frame names a different type, serialiser or key than
    the handle that asked for it.  Nothing in the payload was unpickled.

    A ``TransportError`` so callers handling transport failures see it, and a
    :class:`~pirn.exceptions.data_integrity_error.DataIntegrityError` (and so a
    ``ValueError``) so callers handling a failed signature check see it too.
    """
