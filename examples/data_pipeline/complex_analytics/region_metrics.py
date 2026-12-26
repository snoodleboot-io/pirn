"""``RegionMetrics`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class RegionMetrics:
    date: str
    by_region: dict[str, dict]  # region → {revenue, orders, sessions}
