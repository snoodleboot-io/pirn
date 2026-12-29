"""HMAC-SHA256 payload signing for DataStore backends.

Prevents insecure deserialization of tampered payloads (security finding C-1).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os

from pirn.exceptions.data_integrity_error import DataIntegrityError
from pirn.exceptions.pirn_config_error import PirnConfigError


class Signer:
    """Signs and verifies cloudpickle payloads with HMAC-SHA256.

    The digest size is fixed at 32 bytes by the SHA256 algorithm.
    """

    __digest_size = 32

    def __init__(self, key: bytes) -> None:
        self.__key = key

    @classmethod
    def from_env(cls, var: str = "PIRN_SIGNING_KEY") -> Signer:
        """Construct a Signer from a base64-encoded key in an environment variable.

        Raises ``ValueError`` if the variable is unset or empty.

        Example::

            import secrets, base64
            key_b64 = base64.b64encode(secrets.token_bytes(32)).decode()
            # Set PIRN_SIGNING_KEY=<key_b64> in your environment, then:
            store = LocalDiskDataStore("/data", signer=Signer.from_env())
        """
        raw = os.environ.get(var)
        if not raw:
            raise PirnConfigError(
                f"Environment variable {var!r} is not set or empty. "
                "Set it to a base64-encoded signing key before constructing a signed DataStore."
            )
        decoded = base64.b64decode(raw)
        if len(decoded) < 32:
            raise PirnConfigError(
                f"Environment variable {var!r} decoded to {len(decoded)} bytes; "
                "HMAC-SHA256 requires at least 32 bytes of key material. "
                'Generate a key with: python -c "import secrets,base64; print(base64.b64encode(secrets.token_bytes(32)).decode())"'
            )
        return cls(decoded)

    @classmethod
    def test_signer(cls) -> Signer:
        """Return a deterministic signer for unit tests.

        Tests that exercise the signing path use this so they don't need
        env-var setup or real key material. **Never use in production.**
        Production signers must come from :meth:`from_env` or a manual
        construction with a per-deployment key.

        Raises:
            PirnConfigError: If called outside a test or CI environment
                (i.e. when PIRN_ENV is not set to "test" or "ci").
        """
        env = os.environ.get("PIRN_ENV", "").lower()
        if env not in ("test", "ci"):
            raise PirnConfigError(
                "Signer.test_signer() must not be called in production. "
                "Set PIRN_ENV=test or PIRN_ENV=ci to use this method in a "
                "test or CI environment. Use Signer.from_env() for production."
            )
        return cls(b"pirn-test-signer-key-not-for-production")

    @property
    def key_id(self) -> str:
        """A short, non-secret name for this signer's key.

        Derived from the key with HMAC, so it reveals nothing about the key
        material, and two signers share it only when they share the key.
        Used where a key needs a public label: the Celery dispatcher names
        its signed serializer after it, so a worker only accepts messages
        signed with its own key.
        """
        return hmac.new(self.__key, b"pirn-signer-key-id", hashlib.sha256).hexdigest()[:16]

    def sign(self, payload: bytes) -> bytes:
        """Prepend a 32-byte HMAC-SHA256 signature to payload."""
        sig = hmac.new(self.__key, payload, hashlib.sha256).digest()
        return sig + payload

    def verify(self, payload: bytes) -> bytes:
        """Verify the HMAC-SHA256 signature and return the raw payload.

        Raises ``DataIntegrityError`` (a ``ValueError``) if the payload is
        too short or the signature does not match.
        """
        # An HMAC failure cannot distinguish malice from damage — that is
        # inherent to the primitive.  Name the likelier causes rather than
        # asserting tampering, so a truncated read or a rotated key does not
        # send an operator into a security investigation.
        if len(payload) < self.__digest_size:
            raise DataIntegrityError(
                f"payload too short to contain a signature "
                f"({len(payload)} bytes, need at least {self.__digest_size}) — "
                "the payload is likely truncated or partially written, "
                "but tampering cannot be ruled out"
            )
        sig, raw = payload[: self.__digest_size], payload[self.__digest_size :]
        expected = hmac.new(self.__key, raw, hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            raise DataIntegrityError(
                "HMAC signature mismatch — the payload may be corrupt, truncated, "
                "signed with a different key, or tampered with"
            )
        return raw
