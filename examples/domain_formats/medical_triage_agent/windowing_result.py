"""``WindowingResult`` — part of the ``examples.domain_formats.medical_triage_agent`` example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class WindowingResult:
    study_id: str
    window_level: float
    window_width: float
    clipped_fraction: float
