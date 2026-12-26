"""``Topic`` for the document analysis example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Topic:
    label: str
    confidence: float
    matched_signals: list[str]
