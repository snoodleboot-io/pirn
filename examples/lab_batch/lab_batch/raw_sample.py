"""``RawSample`` for the lab_batch example."""

from dataclasses import dataclass


@dataclass
class RawSample:
    sample_id: str
    patient_id: str
    collected_at: str
    measurements: dict[str, float]  # biomarker → raw value
