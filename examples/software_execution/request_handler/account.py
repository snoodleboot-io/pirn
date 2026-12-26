"""``Account`` for the request_handler example."""

from dataclasses import dataclass


@dataclass
class Account:
    account_id: str
    plan: str
    quota_remaining: int
