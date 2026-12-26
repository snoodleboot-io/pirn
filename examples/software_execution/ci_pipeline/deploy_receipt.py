"""``DeployReceipt`` for the ci_pipeline example."""

from dataclasses import dataclass


@dataclass
class DeployReceipt:
    environment: str
    image_tag: str
    deployed_at: float
