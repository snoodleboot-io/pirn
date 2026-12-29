"""``SignedCelerySerializer`` — HMAC-signed pickle for Celery task and result bodies.

:class:`~pirn.engine.dispatchers.celery_dispatcher.CeleryDispatcher` ships
knots and their inputs to workers, and results back, as pickles, because
neither is JSON-serialisable.  Both travel through the broker and the result
backend — a Redis or RabbitMQ instance that other services, and whoever
compromises them, can write to.  A worker that unpickles a message from the
broker runs whatever code that message names, so plain ``pickle`` there is a
remote-code-execution sink on every worker and on the driver.

This serializer signs the pickled body with a
:class:`~pirn.backends.signer.Signer` on encode and verifies it on decode,
before ``pickle.loads`` sees a byte.  It is registered with kombu under a name
derived from the signer's :attr:`~pirn.backends.signer.Signer.key_id`, and
the app is told to *accept only that name* for tasks and results.  The
content-type header is what chooses kombu's decoder, and it is not covered by
the HMAC; the accept list is what pins it: a message claiming to be
``application/x-python-serialize`` (plain pickle) or anything else is refused
by kombu before any decoder runs.
"""

from __future__ import annotations

import pickle
from typing import TYPE_CHECKING, Any, ClassVar

from pirn.backends.signer import Signer
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.data_integrity_error import DataIntegrityError

if TYPE_CHECKING:
    from celery import Celery


class SignedCelerySerializer:
    """A kombu serializer that signs pickled bodies, and the app settings that require it.

    Parameters
    ----------
    signer:
        Signs every task and result body.  The driver and every worker must
        use the same key.
    """

    _name_prefix: ClassVar[str] = "pirn-signed-pickle"
    _content_type_prefix: ClassVar[str] = "application/x-pirn-signed-pickle"

    def __init__(self, signer: Signer) -> None:
        if not isinstance(signer, Signer):
            raise TypeError(
                f"SignedCelerySerializer: signer must be a Signer, got {type(signer).__name__}"
            )
        self._signer = signer
        self._name = f"{SignedCelerySerializer._name_prefix}-{signer.key_id}"
        self._content_type = f"{SignedCelerySerializer._content_type_prefix}-{signer.key_id}"

    @property
    def name(self) -> str:
        """The kombu serializer name; unique to the signing key."""
        return self._name

    @property
    def content_type(self) -> str:
        """The content type messages encoded with this serializer carry."""
        return self._content_type

    def encode(self, body: Any) -> bytes:
        """Pickle *body* and prefix its HMAC."""
        return self._signer.sign(pickle.dumps(body, protocol=5))

    def decode(self, data: bytes | bytearray | memoryview) -> Any:
        """Verify *data*'s HMAC, then unpickle it.

        Raises:
            DataIntegrityError: If the message is unsigned, truncated, signed
                with another key or tampered with.  Nothing was unpickled.
        """
        try:
            raw = self._signer.verify(bytes(data))
        except DataIntegrityError as exc:
            raise DataIntegrityError(
                f"CeleryDispatcher: refusing to unpickle a Celery message whose signature "
                f"check failed ({exc})"
            ) from exc
        return pickle.loads(raw)

    def install(self, app: Celery) -> None:
        """Register the serializer with kombu and make *app* send and accept only it.

        Sets ``task_serializer``, ``result_serializer``, ``accept_content``
        and ``result_accept_content``, so a message or result in any other
        format — plain pickle included — is refused before it is decoded.
        """
        serialization = OptionalDependency.require("kombu.serialization", extra="celery")
        serialization.register(
            self._name,
            self.encode,
            self.decode,
            content_type=self._content_type,
            content_encoding="binary",
        )
        app.conf.update(
            task_serializer=self._name,
            result_serializer=self._name,
            accept_content=[self._name],
            result_accept_content=[self._name],
        )
