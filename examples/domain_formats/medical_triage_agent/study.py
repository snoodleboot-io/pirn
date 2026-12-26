"""``Study`` — part of the ``examples.domain_formats.medical_triage_agent`` example."""

from __future__ import annotations

from dataclasses import dataclass

from examples.domain_formats.medical_triage_agent.dicom_record import DicomRecord


@dataclass(frozen=True)
class Study:
    study_id: str
    records: tuple[DicomRecord, ...]

    @property
    def modality(self) -> str:
        return self.records[0].modality if self.records else "UNKNOWN"

    @property
    def n_pixels(self) -> int:
        return sum(len(r.pixel_data) // 4 for r in self.records)
