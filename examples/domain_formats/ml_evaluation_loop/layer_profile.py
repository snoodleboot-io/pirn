"""``LayerProfile`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LayerProfile:
    model_id: str
    total_params: int
    layer_count: int
    memory_mb: float
    compute_ops_per_sample: int
