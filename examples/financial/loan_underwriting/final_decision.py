"""``FinalDecision`` record for the loan underwriting example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FinalDecision:
    app_id: str
    applicant: str
    track: str
    approved: bool
    offered_amount: float
    interest_rate: float
    term_months: int
    conditions: list[str]
