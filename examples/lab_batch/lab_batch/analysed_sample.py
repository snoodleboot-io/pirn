"""``AnalysedSample`` for the lab_batch example."""

from dataclasses import dataclass


@dataclass
class AnalysedSample:
    sample_id: str
    patient_id: str
    measurements: dict[str, float]
    flags: list[str]  # biomarkers outside reference range
    critical: bool  # any value critically abnormal
