"""``InventoryCheck`` for the sub_tapestry example."""

from dataclasses import dataclass


@dataclass
class InventoryCheck:
    available: bool
    items_found: list[str]
    items_missing: list[str]
