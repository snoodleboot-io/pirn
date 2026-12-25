"""``GenomicsRecord`` — single sample/locus genotype snapshot.

PHI safety:
    ``sample_id`` never appears in :meth:`_pirn_audit_dict`: the audit dict is
    what the lineage store, emitters and content hasher persist, and a sample
    identifier is a direct identifier under HIPAA Safe Harbor. The audit dict
    carries ``sample_id_hash`` instead — a keyed pseudonym from
    :meth:`~pirn_health.clinical.phi_hasher.PhiHasher.lineage_pseudonym`, so
    two samples remain distinguishable (and cannot collide into one lineage
    identity) without the raw value being written anywhere. The pseudonym is
    keyed because a plain hash of an identifier can be reversed by hashing
    candidate identifiers. Set ``PIRN_HEALTH_PHI_SALT`` to make it stable
    across processes; see :mod:`pirn_health.clinical.phi_hasher`. It is a
    pseudonym for joining, not de-identified data for export: exports go
    through :class:`~pirn_health.clinical.phi_redactor.PHIRedactor`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pirn.core.pirn_opaque_value import PirnOpaqueValue

from pirn_health.clinical.phi_hasher import PhiHasher


@dataclass(frozen=True)
class GenomicsRecord(PirnOpaqueValue):
    """Per-sample, per-locus genotype call with quality."""

    sample_id: str = ""
    locus: str = ""
    genotype: str = ""
    quality_score: float = 0.0

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {
            "sample_id_hash": PhiHasher.lineage_pseudonym(self.sample_id),
            "locus": self.locus,
            "genotype": self.genotype,
            "quality_score": self.quality_score,
        }
