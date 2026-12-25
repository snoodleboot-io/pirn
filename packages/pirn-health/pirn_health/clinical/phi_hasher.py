"""``PhiHasher`` — shared salted SHA-256 hashing for PHI identifier fields.

:class:`~pirn_health.clinical.phi_redactor.PHIRedactor` and
:class:`~pirn_health.assemblers.fhir_patient_assembler.FhirPatientAssembler`
both need to turn a raw identifier (``patient_id``, ``encounter_id``) into a
stable opaque token. This class is the single implementation both call, so
the two sites cannot silently diverge into two different hashing schemes.

It also makes the pseudonym a PHI-bearing record shows in its audit view
(:meth:`PhiHasher.lineage_pseudonym`). The audit view is what run history,
emitters and the content hasher persist, so the pseudonym must keep two
subjects apart without letting a reader recover the identifier. A plain hash
of the identifier does not: identifiers come from a small, guessable space, so
hashing candidates recovers them. The pseudonym is therefore keyed.

Algorithm:
    1. Concatenate salt and value as ``f"{salt}|{value}"``.
    2. Compute the SHA-256 digest of the UTF-8 encoding.
    3. Truncate the hex digest to 16 characters for a compact stable token.

    For a lineage pseudonym:

    1. Take the key from the ``PIRN_HEALTH_PHI_SALT`` environment variable.
       When it is unset or empty, draw a random 32-byte key once per process
       and log a warning.
    2. Compute HMAC-SHA-256 of the UTF-8 identifier under that key.

    With the variable set, a pseudonym is stable across processes and
    machines that share it, so recordings replay anywhere. Without it, a
    pseudonym is stable only inside one process: nothing leaks, and a replay
    in another process sees a different hash and does not match.

Math:
    $$\\text{token}(v) = \\text{SHA-256}(\\text{salt} \\| v)[:16]$$

References:
    - HIPAA Safe Harbor: https://www.hhs.gov/hipaa/for-professionals/privacy/special-topics/de-identification/
    - SHA-256: https://nvlpubs.nist.gov/nistpubs/FIPS/NIST.FIPS.180-4.pdf
    - HMAC: https://www.rfc-editor.org/rfc/rfc2104
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import os
import secrets
from typing import ClassVar


class PhiHasher:
    """Shared salted SHA-256 hashing for PHI identifier fields."""

    #: The environment variable holding the deployment's lineage pseudonym key.
    _salt_variable: ClassVar[str] = "PIRN_HEALTH_PHI_SALT"
    #: The random key used when the variable is unset; drawn once per process.
    _process_key: ClassVar[bytes | None] = None
    _log: ClassVar[logging.Logger] = logging.getLogger(__name__)

    @staticmethod
    def hash_identifier(salt: str, value: str) -> str:
        """Return a stable 16-character opaque token for ``value`` under ``salt``."""
        digest = hashlib.sha256(f"{salt}|{value}".encode()).hexdigest()
        return digest[:16]

    @staticmethod
    def lineage_pseudonym(value: str) -> str:
        """Return the keyed pseudonym a record's audit view shows for ``value``.

        Args:
            value: A direct identifier (subject id, sample id).

        Returns:
            ``"hmac-sha256:<hex>"``. Equal identifiers give equal pseudonyms
            under one key; the identifier cannot be recovered without the key.
        """
        digest = hmac.new(PhiHasher._lineage_key(), value.encode(), hashlib.sha256).hexdigest()
        return f"hmac-sha256:{digest}"

    @staticmethod
    def _lineage_key() -> bytes:
        """The deployment key, or this process's random key when none is configured."""
        configured = os.environ.get(PhiHasher._salt_variable, "")
        if configured:
            return configured.encode()
        if PhiHasher._process_key is None:
            PhiHasher._process_key = secrets.token_bytes(32)
            PhiHasher._log.warning(
                "%s is not set: PHI pseudonyms in lineage use a random per-process key, "
                "so recordings of PHI-bearing records will not replay in another process",
                PhiHasher._salt_variable,
            )
        return PhiHasher._process_key
