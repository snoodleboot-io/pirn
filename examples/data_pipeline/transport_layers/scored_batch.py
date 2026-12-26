"""``ScoredBatch`` for the transport layers example."""

from dataclasses import dataclass


@dataclass
class ScoredBatch:
    rows: list[dict]
    mean_score: float
