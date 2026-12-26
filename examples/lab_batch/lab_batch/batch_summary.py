"""``BatchSummary`` for the lab_batch example."""

from dataclasses import dataclass

from examples.lab_batch.lab_batch.sample_report import SampleReport


@dataclass
class BatchSummary:
    total: int
    normal: int
    flagged: int
    critical: int
    reports: list[SampleReport]
