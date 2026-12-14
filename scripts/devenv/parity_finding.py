"""``ParityFinding`` — one way a local venv differs from what CI installs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar


@dataclass(frozen=True)
class ParityFinding:
    """A requirement CI's environment satisfies and the local venv does not.

    ``origin`` names what pulled the requirement in: the package itself
    (``pirn-core``), one of its extras (``pirn-core[heic]``), a companion requirement
    or a CI tool set (``lint tools``). ``chain`` is the path from that origin to the
    requirement, for a transitive one.
    """

    missing: ClassVar[str] = "missing"
    wrong_version: ClassVar[str] = "version"
    not_editable: ClassVar[str] = "not-editable"
    stale_build: ClassVar[str] = "stale-build"
    unparseable: ClassVar[str] = "unparseable"
    _advisory_kinds: ClassVar[frozenset[str]] = frozenset({"unparseable"})

    kind: str
    origin: str
    requirement: str
    detail: str = ""
    chain: tuple[str, ...] = ()

    @property
    def fatal(self) -> bool:
        return self.kind not in self._advisory_kinds

    def describe(self) -> str:
        via = f" (via {' -> '.join(self.chain)})" if self.chain else ""
        detail = f": {self.detail}" if self.detail else ""
        return f"{self.kind:<12} {self.origin}: {self.requirement}{via}{detail}"
