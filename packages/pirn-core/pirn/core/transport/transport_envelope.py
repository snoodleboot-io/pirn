"""``TransportEnvelope`` — the signed frame every serialising transport writes.

A transport that keeps knot outputs outside the process (a directory, an
object-store bucket, a Valkey key) reads back bytes that someone else may have
written.  If those bytes reach ``pickle.loads`` unverified, whoever can write
to the storage can run code in this process.  The envelope closes that:

Wire format
-----------
::

    [HMAC-SHA256 (32 bytes), when a signer is configured]
    magic            b"PIRNT\\x01"
    u16 + bytes      type name     (the value's qualified class name)
    u16 + bytes      format name   (the serialiser that wrote the body)
    u32 + bytes      key           (where the transport stored the payload)
    body

The signature covers the whole frame, not only the body.  The type name and
the format name are what choose the deserialiser, and the key is where the
payload was meant to live, so swapping any of them — steering the reader to
``pickle`` for bytes written as ``.npy``, or moving a validly signed payload to
another key — fails verification like a tampered body does.

Reading
-------
:meth:`TransportEnvelope.open` verifies the HMAC, then checks the frame
against the handle that asked for it, and only then deserialises.  Nothing is
unpickled before verification succeeds; a failure raises
:class:`~pirn.core.transport.transport_integrity_error.TransportIntegrityError`
naming what failed.

Without a signer the frame is written and checked the same way, minus the
HMAC.  That is for storage only this process can write: a private directory
(:class:`~pirn.core.transport.filesystem_transport.FilesystemTransport` with
no ``base_dir``), or a deployment that opted out with ``allow_unsigned=True``.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.backends.signer import Signer
from pirn.core.transport.serialised_value import SerialisedValue
from pirn.core.transport.serializers.pickle_serializer import PickleSerializer
from pirn.core.transport.serializers.serializer import Serializer
from pirn.core.transport.serializers.serializer_registry import SerializerRegistry
from pirn.core.transport.transport_error import TransportError
from pirn.core.transport.transport_integrity_error import TransportIntegrityError
from pirn.exceptions.data_integrity_error import DataIntegrityError


class TransportEnvelope:
    """Serialise, frame and sign a transport payload; verify and read it back.

    Parameters
    ----------
    owner:
        Name of the transport using the envelope, for error messages.
    registry:
        Chooses the serialiser for a value on write, and maps a recorded
        format name back to it on read.
    signer:
        Signs every frame on write and verifies it on read.  ``None`` writes
        and reads unsigned frames: the caller has established that nobody
        else can write the storage, or opted out explicitly.
    """

    _magic: ClassVar[bytes] = b"PIRNT\x01"

    def __init__(self, owner: str, *, registry: SerializerRegistry, signer: Signer | None) -> None:
        self._owner = owner
        self._registry = registry
        self._signer = signer

    @property
    def signed(self) -> bool:
        """Whether frames are HMAC-signed."""
        return self._signer is not None

    def serialise(self, value: Any) -> SerialisedValue:
        """Serialise *value* with the registry's choice of serialiser.

        Raises:
            SerialiserError: If the chosen serialiser cannot serialise it.
        """
        format_name, serialiser = self._registry.select(value)
        return SerialisedValue(
            type_name=f"{type(value).__module__}.{type(value).__qualname__}",
            format_name=format_name,
            body=serialiser.serialise(value),
        )

    def seal(self, value: SerialisedValue, *, key: str) -> bytes:
        """Frame *value* for storage under *key*, and sign the frame.

        Args:
            value: What :meth:`serialise` returned.
            key: Where the transport stores the payload; :meth:`open` must be
                given the same key.

        Returns:
            The bytes to store.
        """
        type_name = value.type_name.encode()
        format_name = value.format_name.encode()
        key_bytes = key.encode()
        frame = b"".join(
            (
                TransportEnvelope._magic,
                len(type_name).to_bytes(2, "big"),
                type_name,
                len(format_name).to_bytes(2, "big"),
                format_name,
                len(key_bytes).to_bytes(4, "big"),
                key_bytes,
                value.body,
            )
        )
        return frame if self._signer is None else self._signer.sign(frame)

    def open(self, payload: bytes, *, key: str, type_name: str) -> Any:
        """Verify *payload*, check it was written for *key* as *type_name*, and deserialise it.

        Args:
            payload: The stored bytes.
            key: Where they were read from.
            type_name: The type the handle says was written.

        Returns:
            The value.

        Raises:
            TransportIntegrityError: If the payload is unsigned where a
                signature is required, its signature does not verify, its
                frame is malformed, or the frame names a different key or
                type.  Raised before anything is deserialised.
            TransportError: If the verified body does not deserialise.
        """
        frame = self._verified(payload, key)
        written_type, format_name, written_key, body_start = self._parse(frame, key)
        if written_key != key:
            raise TransportIntegrityError(
                f"{self._owner}: payload at {key!r} was written for key {written_key!r}; "
                "refusing to deserialise it"
            )
        if written_type != type_name:
            raise TransportIntegrityError(
                f"{self._owner}: type tag mismatch at {key!r}: the payload was written as "
                f"{written_type!r} but the handle expects {type_name!r}; refusing to "
                "deserialise it"
            )
        serialiser = self._serialiser_for(format_name, key)
        try:
            return serialiser.deserialise_buffer(memoryview(frame)[body_start:], type_name)
        except Exception as exc:
            raise TransportError(
                f"{self._owner}: cannot deserialise {type_name} from {key!r}: {exc}"
            ) from exc

    def _verified(self, payload: bytes, key: str) -> bytes:
        """Strip and check the HMAC; the frame itself when unsigned."""
        if self._signer is None:
            return payload
        if payload.startswith(TransportEnvelope._magic):
            raise TransportIntegrityError(
                f"{self._owner}: payload at {key!r} is unsigned, but this transport "
                "requires a signature; refusing to deserialise it"
            )
        try:
            return self._signer.verify(payload)
        except DataIntegrityError as exc:
            raise TransportIntegrityError(
                f"{self._owner}: signature check failed for {key!r} ({exc}); refusing "
                "to deserialise it"
            ) from exc

    def _parse(self, frame: bytes, key: str) -> tuple[str, str, str, int]:
        """Split a frame into type name, format name, key and the body's offset."""
        magic = TransportEnvelope._magic
        if not frame.startswith(magic):
            raise TransportIntegrityError(
                f"{self._owner}: payload at {key!r} is not a pirn transport frame "
                "(written by another program, or by a pirn without signed frames); "
                "refusing to deserialise it"
            )
        offset = len(magic)
        fields: list[str] = []
        for width in (2, 2, 4):
            if offset + width > len(frame):
                raise self._truncated(key)
            length = int.from_bytes(frame[offset : offset + width], "big")
            offset += width
            if offset + length > len(frame):
                raise self._truncated(key)
            try:
                fields.append(frame[offset : offset + length].decode())
            except UnicodeDecodeError as exc:
                raise TransportIntegrityError(
                    f"{self._owner}: payload at {key!r} has an undecodable frame header; "
                    "refusing to deserialise it"
                ) from exc
            offset += length
        written_type, format_name, written_key = fields
        return written_type, format_name, written_key, offset

    def _truncated(self, key: str) -> TransportIntegrityError:
        return TransportIntegrityError(
            f"{self._owner}: payload at {key!r} has a truncated frame header; refusing "
            "to deserialise it"
        )

    def _serialiser_for(self, format_name: str, key: str) -> Serializer:
        """The serialiser the frame says wrote the body — pickle only by name."""
        if format_name == PickleSerializer.format_name:
            return PickleSerializer()
        try:
            return self._registry.get_by_type_name(format_name)
        except Exception as exc:
            raise TransportError(
                f"{self._owner}: payload at {key!r} was written with {format_name!r}, "
                f"which this process cannot read: {exc}"
            ) from exc
