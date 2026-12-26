"""``QualityReport`` for the ci_pipeline example."""

from dataclasses import dataclass


@dataclass
class QualityReport:
    tool: str
    issues: int
    duration_ms: float
