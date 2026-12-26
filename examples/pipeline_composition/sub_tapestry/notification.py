"""``Notification`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class Notification:
    order_id: str
    channel: str
    message: str
    sent: bool
