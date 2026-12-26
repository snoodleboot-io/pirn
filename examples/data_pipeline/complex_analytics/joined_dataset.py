"""``JoinedDataset`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class JoinedDataset:
    date: str
    order_rows: list[dict]
    event_rows: list[dict]
    active_users: int
