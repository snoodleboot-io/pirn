"""``BatchInferencePipeline`` — run batch inference over a dataset.

Not implemented yet. ``process()`` validates its inputs and then raises
``NotImplementedError``; the real knot needs the loaded model artifact and the feature rows to run inference in batches and write predictions to a sink.
No synthetic result is produced.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_ml.types.model_manifest import ModelManifest
from pirn_ml.types.split_manifest import SplitManifest


class BatchInferencePipeline(Knot):
    """Run batch inference on a dataset and write predictions to a sink; not implemented, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        model: Knot,
        split: Knot,
        batch_size: Knot | int = 256,
        output_column: Knot | str = "prediction",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            model=model,
            split=split,
            batch_size=batch_size,
            output_column=output_column,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        model: ModelManifest,
        split: SplitManifest,
        batch_size: int = 256,
        output_column: str = "prediction",
        **_: Any,
    ) -> Mapping[str, Any]:
        """Validate inputs, then raise ``NotImplementedError`` (real implementation pending).

        Args:
            model: ModelManifest reference to use for inference.
            split: SplitManifest whose test partition is used as the inference dataset.
            batch_size: Number of rows per batch; must be an int >= 1.
            output_column: Non-empty name for the prediction output column.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If batch_size < 1 or output_column is empty.
            NotImplementedError: Always, once inputs validate.
        """
        if not isinstance(batch_size, int) or batch_size < 1:
            raise ValueError("BatchInferencePipeline: batch_size must be an int >= 1")
        if not isinstance(output_column, str) or not output_column:
            raise ValueError("BatchInferencePipeline: output_column must be a non-empty string")
        raise NotImplementedError(
            "BatchInferencePipeline: real implementation needs the loaded model artifact and the "
            "feature rows to run inference in batches and write predictions to a sink; no synthetic "
            "result is produced"
        )
