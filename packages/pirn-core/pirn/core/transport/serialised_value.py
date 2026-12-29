"""``SerialisedValue`` — a knot output turned into bytes, with the names that read it back."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class SerialisedValue:
    """What :meth:`TransportEnvelope.serialise <pirn.core.transport.transport_envelope.TransportEnvelope.serialise>` produced.

    Fields
    ------
    type_name:
        Fully qualified class name of the value; becomes
        :attr:`TransportHandle.type_name <pirn.core.transport.transport_handle.TransportHandle.type_name>`.
    format_name:
        Which serialiser wrote :attr:`body`: a registered type's qualified
        name, or ``"pickle"``.
    body:
        The serialised bytes, before framing and signing.
    """

    type_name: str
    format_name: str
    body: bytes
