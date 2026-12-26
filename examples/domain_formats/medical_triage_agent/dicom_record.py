"""``DicomRecord`` — part of the ``examples.domain_formats.medical_triage_agent`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class DicomRecord:
    """Matches the record schema emitted by ``DicomFormat.decode()``."""

    patient_id: str
    modality: str
    study_date: str
    series_number: int
    rows: int
    columns: int
    pixel_data: bytes
    metadata: dict[str, str]
