"""``ModelArtifact`` — part of the ``examples.domain_formats.ml_evaluation_loop`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ModelArtifact:
    model_id: str
    framework: str
    task: str
    tensors: dict  # layer_name -> {dtype, shape, data}
    metadata: dict
