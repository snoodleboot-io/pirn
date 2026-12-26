"""``PackingSlip`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class PackingSlip:
    order_id: str
    items: list[str]
    weight_kg: float
