"""``UserProfile`` for the request_handler example."""

from dataclasses import dataclass


@dataclass
class UserProfile:
    user_id: str
    name: str
    email: str
