"""``SampleReport`` for the lab_batch example."""

from dataclasses import dataclass


@dataclass
class SampleReport:
    sample_id: str
    patient_id: str
    status: str  # "normal" | "flagged" | "critical"
    flags: list[str]
    narrative: str
