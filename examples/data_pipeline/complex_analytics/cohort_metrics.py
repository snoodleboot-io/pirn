"""``CohortMetrics`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class CohortMetrics:
    date: str
    by_cohort: dict[str, dict]  # cohort → {revenue, retention}
