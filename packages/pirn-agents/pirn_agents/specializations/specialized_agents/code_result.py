"""``CodeResult`` — generated code plus what was and was not checked about it."""

from __future__ import annotations

from typing import Any

from pirn_agents.specializations.base.agent_result import AgentResult
from pirn_agents.specializations.specialized_agents.code_result_frame import CodeResultFrame


class CodeResult(AgentResult[CodeResultFrame, str]):
    """Generated code (``data``) and its :class:`CodeResultFrame` (``metadata``).

    Read ``metadata.tests_run`` before trusting the code: it is ``False``
    whenever no tests were executed, which is always the case for
    :class:`CodeAgent`.
    """

    def __init__(self, code: str, *, lint_warnings: int, tests_run: bool) -> None:
        """Build the result.

        Args:
            code: The generated code.
            lint_warnings: How many lint warnings the code produced.
            tests_run: Whether the code was executed against tests.
        """
        super().__init__(
            metadata=CodeResultFrame(lint_warnings=lint_warnings, tests_run=tests_run),
            data=code,
        )

    def _pirn_audit_dict(self) -> dict[str, Any]:
        audit = dict(super()._pirn_audit_dict())
        audit["code"] = self.data
        return audit
