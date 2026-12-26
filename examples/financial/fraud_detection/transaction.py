"""``Transaction`` — the payment under assessment."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Transaction:
    """A single card or wire transaction."""

    txn_id: str
    account_id: str
    amount: float
    merchant: str
    country: str
    device_id: str | None
