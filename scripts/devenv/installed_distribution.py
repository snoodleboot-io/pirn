"""``InstalledDistribution`` — one distribution as a virtualenv's metadata records it."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from importlib.metadata import Distribution
from pathlib import Path
from typing import ClassVar
from urllib.parse import unquote, urlparse


@dataclass(frozen=True)
class InstalledDistribution:
    """Name, version, ``Requires-Dist`` and editable source of an installed distribution.

    Stdlib only: the parity check builds these from ``importlib.metadata`` inside the
    venv it inspects, and tests build them by hand as a fake installed set.
    """

    _separators: ClassVar[re.Pattern[str]] = re.compile(r"[-_.]+")

    name: str
    version: str
    requires: tuple[str, ...] = ()
    editable_location: Path | None = None

    @classmethod
    def canonical(cls, name: str) -> str:
        """PEP 503 normalised name, the form ``packaging.utils.canonicalize_name`` gives."""
        return cls._separators.sub("-", name).lower()

    @classmethod
    def from_metadata(cls, distribution: Distribution) -> InstalledDistribution:
        return cls(
            name=cls.canonical(str(distribution.metadata["Name"])),
            version=distribution.version,
            requires=tuple(distribution.requires or ()),
            editable_location=cls._editable_location(distribution.read_text("direct_url.json")),
        )

    @staticmethod
    def _editable_location(direct_url: str | None) -> Path | None:
        """The source directory of a PEP 660 editable install, from ``direct_url.json``."""
        if not direct_url:
            return None
        payload = json.loads(direct_url)
        dir_info = payload.get("dir_info") or {}
        url = str(payload.get("url", ""))
        if not dir_info.get("editable") or not url.startswith("file:"):
            return None
        return Path(unquote(urlparse(url).path))
