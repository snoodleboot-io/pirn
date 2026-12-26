"""``EventsSnapshot`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class EventsSnapshot:
    date: str
    rows: list[dict]

    @property
    def session_count(self) -> int:
        return len({r["session_id"] for r in self.rows})
