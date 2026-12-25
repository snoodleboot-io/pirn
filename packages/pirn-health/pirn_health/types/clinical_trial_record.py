"""``ClinicalTrialRecord`` — visit-level clinical trial observation.

PHI safety:
    ``subject_id`` never appears in :meth:`_pirn_audit_dict` — see
    :mod:`pirn_health.types.genomics_record` for the rule. The audit dict
    carries ``subject_id_hash``, a keyed pseudonym
    (:meth:`~pirn_health.clinical.phi_hasher.PhiHasher.lineage_pseudonym`)
    that keeps two subjects distinct in lineage without persisting the
    identifier or a hash it can be recovered from.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from pirn.core.pirn_opaque_value import PirnOpaqueValue

from pirn_health.clinical.phi_hasher import PhiHasher


@dataclass(frozen=True)
class ClinicalTrialRecord(PirnOpaqueValue):
    """Subject observation at a specific trial visit."""

    trial_id: str = ""
    subject_id: str = ""
    visit_number: int = 0
    observation_codes: tuple[str, ...] = ()
    observed_at: datetime = datetime(1970, 1, 1, tzinfo=UTC)

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {
            "trial_id": self.trial_id,
            "subject_id_hash": PhiHasher.lineage_pseudonym(self.subject_id),
            "visit_number": self.visit_number,
            "observation_codes": list(self.observation_codes),
            "observed_at": self.observed_at.isoformat(),
        }
