"""``PaymentAuth`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class PaymentAuth:
    authorized: bool
    auth_code: str
    amount: float
