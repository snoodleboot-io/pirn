"""``Order`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class Order:
    order_id: str
    customer: str
    items: list[str]
    total: float
