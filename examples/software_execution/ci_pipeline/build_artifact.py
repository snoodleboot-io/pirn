"""``BuildArtifact`` for the ci_pipeline example."""

from dataclasses import dataclass


@dataclass
class BuildArtifact:
    image_tag: str
    size_bytes: int
