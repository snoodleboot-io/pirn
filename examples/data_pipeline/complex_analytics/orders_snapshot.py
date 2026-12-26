"""``OrdersSnapshot`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class OrdersSnapshot:
    date: str
    rows: list[dict]

    @property
    def revenue(self) -> float:
        return sum(r["amount"] for r in self.rows)
