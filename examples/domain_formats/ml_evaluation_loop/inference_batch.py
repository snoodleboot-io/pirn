"""``InferenceBatch`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class InferenceBatch:
    model_id: str
    batch_id: int
    predictions: tuple[float, ...]
    latency_ms: float
    throughput_samples_per_sec: float
