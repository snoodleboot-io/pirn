"""``RouteCandidate`` — a typed routing target with a confidence floor."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pirn.core.pirn_opaque_value import PirnOpaqueValue

from pirn_agents.tools.tool_factory import ToolFactory


@dataclass(frozen=True)
class RouteCandidate(PirnOpaqueValue):
    """One typed candidate the router may dispatch to.

    Attributes
    ----------
    name:
        Stable identifier used to look this candidate's confidence up and to
        report which candidate handled (or was skipped for) a request.
    tool:
        The tool capability called when this candidate is chosen.
    min_confidence:
        The minimum confidence (0.0-1.0) this candidate requires before the
        fallback chain will invoke it; below it the chain skips to the next.
    """

    name: str
    tool: ToolFactory
    min_confidence: float = 0.0

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "tool": self.tool.name,
            "min_confidence": self.min_confidence,
        }

    def __pirn_canonical__(self) -> dict[str, Any]:
        """Return the content-hash form, carrying the capability itself rather than its name.

        The audit form reduces the tool to ``tool.name``, which is not an
        identity; the capability's own canonical form decides whether two
        candidates route to the same tool (PIR-840).
        """
        return {
            "__pirn_type__": "route_candidate",
            "name": self.name,
            "tool": self.tool,
            "min_confidence": self.min_confidence,
        }
