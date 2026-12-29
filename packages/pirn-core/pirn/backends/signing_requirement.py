"""``SigningRequirement`` — the signer-or-explicit-opt-out rule for pickle readers.

Unpickling bytes that another party can write — a shared directory, an
object-store bucket, a Valkey/Redis key, a Celery broker — is a
remote-code-execution sink: a crafted pickle runs code the moment it is
loaded.  Every pirn component that unpickles such bytes therefore takes a
:class:`~pirn.backends.signer.Signer` and verifies the HMAC before it
unpickles anything.  Running without one is allowed only when the caller says
so with ``allow_unsigned=True`` *and* the environment sets
``PIRN_ALLOW_UNSIGNED=1`` — the same two-key opt-out the data stores use — and
it logs a warning naming the risk.
"""

from __future__ import annotations

import logging
import os
from typing import ClassVar

from pirn.backends.signer import Signer


class SigningRequirement:
    """Enforce "a signer, or an explicit and loud opt-out" at construction time."""

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)

    @staticmethod
    def enforce(owner: str, *, signer: Signer | None, allow_unsigned: bool, sink: str) -> None:
        """Refuse an unsigned reader of shared bytes unless the caller opted out.

        Args:
            owner: Name of the component being constructed, for messages.
            signer: The signer the caller passed, if any.
            allow_unsigned: The caller's explicit acknowledgement that the
                backing storage is inside its own trust boundary.
            sink: What would unpickle the bytes (``"pickle.loads"``, say),
                named in the error and in the warning.

        Raises:
            TypeError: If ``signer`` is not a ``Signer`` or ``None``, or
                ``allow_unsigned`` is not a ``bool``.
            ValueError: If neither a signer nor ``allow_unsigned=True`` is
                given, or ``allow_unsigned=True`` is given without
                ``PIRN_ALLOW_UNSIGNED=1`` in the environment.
        """
        if signer is not None and not isinstance(signer, Signer):
            raise TypeError(f"{owner}: signer must be a Signer, got {type(signer).__name__}")
        if not isinstance(allow_unsigned, bool):
            raise TypeError(
                f"{owner}: allow_unsigned must be a bool, got {type(allow_unsigned).__name__}"
            )
        if signer is not None:
            return
        if not allow_unsigned:
            raise ValueError(
                f"{owner}: refusing to construct without a signer. {sink} on bytes "
                "another party can write is a remote-code-execution sink. Pass "
                "`signer=` (production) or `allow_unsigned=True` (single-tenant "
                "dev / test only) to acknowledge the trust-boundary assumption."
            )
        if os.environ.get("PIRN_ALLOW_UNSIGNED") != "1":
            raise ValueError(
                f"{owner}: allow_unsigned=True requires the environment variable "
                "PIRN_ALLOW_UNSIGNED=1 to be set. This prevents accidental unsigned "
                "readers in production. Set PIRN_ALLOW_UNSIGNED=1 only in development "
                "or test environments."
            )
        SigningRequirement._logger.warning(
            "%s constructed without HMAC signing (allow_unsigned=True). %s on bytes "
            "another party can write is a remote-code-execution sink: anyone who can "
            "write to the backing storage can run code in this process. Ensure that "
            "storage is within the same trust boundary as this process.",
            owner,
            sink,
        )
