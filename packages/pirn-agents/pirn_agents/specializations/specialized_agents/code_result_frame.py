"""``CodeResultFrame`` — facts about how a :class:`CodeResult` was produced."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pirn.core.pirn_opaque_value import PirnOpaqueValue


@dataclass(frozen=True)
class CodeResultFrame(PirnOpaqueValue):
    """What :class:`CodeAgent` did, and did not, check about the generated code.

    Attributes
    ----------
    lint_warnings:
        How many warnings the lint pass reported for the code.
    tests_run:
        Whether the generated code was executed against tests. ``CodeAgent``
        has no sandboxed test runner, so this is ``False`` for every result:
        the code is unverified beyond linting.
    """

    lint_warnings: int
    tests_run: bool

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"lint_warnings": self.lint_warnings, "tests_run": self.tests_run}
