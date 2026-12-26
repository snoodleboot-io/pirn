"""``CheckoutResult`` for the ci_pipeline example."""

from dataclasses import dataclass


@dataclass
class CheckoutResult:
    commit_sha: str
    branch: str
    files_changed: int
