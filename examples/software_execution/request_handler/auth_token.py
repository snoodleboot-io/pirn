"""``AuthToken`` for the request_handler example."""

from dataclasses import dataclass


@dataclass
class AuthToken:
    user_id: str
    scopes: list
