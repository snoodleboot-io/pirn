"""``PigRunDataProcessor`` — process inline-inspection (pigging) run data.

Not implemented yet. This knot will: parse an ILI pig-run data file into an anomaly feature
table. ``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic
result is produced.

References:
    - ASME B31.8S-2022 — Managing System Integrity of Gas Pipelines.
    - NACE SP0102-2010, In-Line Inspection of Pipelines.
    - API 1163:2013, In-Line Inspection Systems Qualification Standard.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class PigRunDataProcessor(Knot):
    """Process raw ILI pig-run data into a feature table reference; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        pipeline_id: Knot | str,
        run_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            pipeline_id=pipeline_id,
            run_path=run_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        pipeline_id: str,
        run_path: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            pipeline_id: Non-empty pipeline identifier string.
            run_path: Non-empty file path to the ILI data file.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(pipeline_id, str) or not pipeline_id:
            raise ValueError("PigRunDataProcessor: pipeline_id must be a non-empty string")
        if not isinstance(run_path, str) or not run_path:
            raise ValueError("PigRunDataProcessor: run_path must be a non-empty string")
        raise NotImplementedError(
            "PigRunDataProcessor: not implemented yet (parsing an ILI pig-run data file (vendor "
            "feature-list formats) into anomaly counts and lengths); no synthetic result is produced"
        )
