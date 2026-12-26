"""``ApiResponse`` for the request_handler example."""

from dataclasses import dataclass


@dataclass
class ApiResponse:
    status: int
    body: dict
    duration_ms: float
