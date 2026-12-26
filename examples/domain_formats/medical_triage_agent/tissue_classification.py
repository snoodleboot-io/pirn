"""``TissueClassification`` — part of the ``examples.domain_formats.medical_triage_agent`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class TissueClassification:
    study_id: str
    primary_tissue: str
    confidence: float
    secondary_findings: list[str]
