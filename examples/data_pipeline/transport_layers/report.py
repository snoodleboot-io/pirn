"""``Report`` for the transport layers example."""

from dataclasses import dataclass


@dataclass
class Report:
    high_value_count: int
    low_value_count: int
    mean_score: float
