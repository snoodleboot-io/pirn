"""The nightly's service images follow the Dependabot-tracked compose pins (PIR-882).

Dependabot bumps the images in docker-compose.test.yml but cannot read the
`services:` images of a workflow. These tests make a bump PR fail until
.github/workflows/real-backends.yml is moved to the same image, so the two never
drift apart silently.
"""

from __future__ import annotations

import re
from pathlib import Path

_repo = Path(__file__).resolve().parents[2]
_workflow = _repo / ".github" / "workflows" / "real-backends.yml"
_compose = _repo / "docker-compose.test.yml"
_image = re.compile(r"^\s*image:\s*(\S+)\s*$")


def _service_images(path: Path, start: str, stop: str | None) -> list[str]:
    """`image:` values between the `start` line and the next `stop` line."""
    lines = path.read_text(encoding="utf-8").splitlines()
    begin = lines.index(start)
    end = len(lines) if stop is None else lines.index(stop, begin)
    return [m.group(1) for line in lines[begin:end] if (m := _image.match(line))]


def _workflow_images() -> list[str]:
    return _service_images(_workflow, "    services:", "    env:")


def _compose_images() -> list[str]:
    return _service_images(_compose, "services:", None)


def test_the_workflow_declares_service_images() -> None:
    # Guards the parser: an empty list would make the next test pass vacuously.
    assert len(_workflow_images()) >= 4


def test_every_nightly_service_image_is_the_one_compose_pins() -> None:
    missing = sorted(set(_workflow_images()) - set(_compose_images()))

    assert missing == [], (
        f"real-backends.yml uses {missing}, which docker-compose.test.yml does not; "
        "move both to the same image (Dependabot only updates the compose file)"
    )


def test_third_party_images_without_a_version_tag_stay_pinned_by_digest() -> None:
    for image in _workflow_images() + _compose_images():
        assert not image.endswith(":latest"), image
        if image.startswith(("versity/", "apache/kafka")):
            assert "@sha256:" in image, image
