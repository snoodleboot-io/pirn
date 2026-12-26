"""``EvaluationThresholds`` — the SLA and accuracy limits a model must meet to be promoted."""

from __future__ import annotations

from typing import ClassVar


class EvaluationThresholds:
    """Fixed promotion limits shared by the metrics and promotion knots."""

    _latency_sla_ms: ClassVar[float] = 100.0
    _memory_sla_mb: ClassVar[float] = 512.0
    _accuracy_threshold: ClassVar[float] = 0.82

    @classmethod
    def latency_sla_ms(cls) -> float:
        """Maximum acceptable p99 latency in milliseconds."""
        return cls._latency_sla_ms

    @classmethod
    def memory_sla_mb(cls) -> float:
        """Maximum acceptable model memory in megabytes."""
        return cls._memory_sla_mb

    @classmethod
    def accuracy_threshold(cls) -> float:
        """Minimum acceptable accuracy."""
        return cls._accuracy_threshold
