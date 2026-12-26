"""``ShipmentLabel`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class ShipmentLabel:
    order_id: str
    tracking_number: str
    carrier: str
