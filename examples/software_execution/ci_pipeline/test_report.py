"""``TestReport`` for the ci_pipeline example."""

from dataclasses import dataclass


@dataclass
class TestReport:
    suite: str
    passed: int
    failed: int
    duration_ms: float
