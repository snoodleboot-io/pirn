"""``UsersSnapshot`` for the complex analytics example."""

from dataclasses import dataclass


@dataclass
class UsersSnapshot:
    date: str
    active_users: int
    new_users: int
