"""``CodeResponseFormatter`` — internal helper Knot for :class:`CodeAgent`.

Wraps the generated code plus linter warnings into a :class:`CodeResult`.
Internal API.

Algorithm:
    1. Receive the generated ``code`` string and ``warnings`` list from
       the linter knot.
    2. Return a :class:`CodeResult` whose data is ``code`` and whose frame
       records ``len(warnings)`` and ``tests_run=False`` — no tests are ever
       executed, and the result says so explicitly.

References:
    - CodeResult: ``pirn_agents.specializations.specialized_agents.code_result``.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_agents.specializations.specialized_agents.code_result import CodeResult


class CodeResponseFormatter(Knot):
    """Wrap the code plus linter warnings into an :class:`CodeResult`."""

    def __init__(
        self,
        *,
        code: Knot,
        warnings: Knot,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            code=code,
            warnings=warnings,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        code: str,
        warnings: list[str],
        **_: Any,
    ) -> CodeResult:
        """Combine code and lint warnings into a CodeResult that reports tests as not run.

        Args:
            code: The generated code string to surface as the response content.
            warnings: The list of lint warning strings produced by the linter.

        Returns:
            A CodeResult whose data is the code, with the lint warning count and
            ``tests_run=False`` in its metadata.
        """
        return CodeResult(code, lint_warnings=len(warnings), tests_run=False)
