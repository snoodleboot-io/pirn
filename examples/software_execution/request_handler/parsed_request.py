"""``ParsedRequest`` for the request_handler example."""

from dataclasses import dataclass


@dataclass
class ParsedRequest:
    path: str
    method: str
    headers: dict
    body: dict
