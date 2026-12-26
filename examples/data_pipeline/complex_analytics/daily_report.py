"""``DailyReport`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class DailyReport:
    date: str
    total_revenue: float
    total_orders: int
    active_users: int
    top_region: str
    region_metrics: dict
    cohort_metrics: dict
