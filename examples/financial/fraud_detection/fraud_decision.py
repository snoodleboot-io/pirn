"""``FraudDecision`` — the final verdict."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FraudDecision:
    """Final verdict with the reasons and signals that produced it."""

    txn_id: str
    verdict: str  # "approved" | "review" | "blocked"
    score: float
    reasons: list[str]
    signals_used: list[str]
