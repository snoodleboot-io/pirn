"""``RawBatch`` for the transport layers example."""

from dataclasses import dataclass


@dataclass
class RawBatch:
    rows: list[dict[str, str]]
    row_count: int
