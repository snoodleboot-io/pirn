"""``LesionSegmenter`` — lesion-segmentation model inference.

Runs the ``nnUNet_predict`` CLI with ``nifti_path`` as ``-i``,
``output_segmentation_path`` as ``-o`` and ``model_name`` as ``-m``, passed
through unchanged, and returns ``output_segmentation_path``. Requires the
nnU-Net ``nnUNet_predict`` executable on ``PATH``; a non-zero exit status
raises ``RuntimeError``.

Algorithm:
    1. Receive nifti_path, model_name, and output_segmentation_path strings.
    2. Validate all are non-empty strings.
    3. Run nnUNet_predict with those paths and model name.
    4. Return output_segmentation_path.

References:
    - Isensee et al. (2021) nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation.
    - MONAI: https://monai.io/
"""

from __future__ import annotations

import asyncio
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class LesionSegmenter(Knot):
    """Segment lesions from a preprocessed MRI."""

    def __init__(
        self,
        *,
        nifti_path: Knot | str,
        model_name: Knot | str,
        output_segmentation_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            nifti_path=nifti_path,
            model_name=model_name,
            output_segmentation_path=output_segmentation_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        nifti_path: str,
        model_name: str,
        output_segmentation_path: str,
        **_: Any,
    ) -> str:
        """Run the configured lesion-segmentation model on the NIfTI input and return the segmentation output path.

        Args:
            nifti_path: Non-empty path to the input NIfTI file.
            model_name: Non-empty model identifier string.
            output_segmentation_path: Non-empty path for the segmentation output.

        Returns:
            Path string for the lesion segmentation output file.

        Raises:
            ValueError: If any argument is empty or not a non-empty string.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("model_name", model_name),
            ("output_segmentation_path", output_segmentation_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"LesionSegmenter: {label} must be a non-empty string")
        cmd = [
            "nnUNet_predict",
            "-i",
            nifti_path,
            "-o",
            output_segmentation_path,
            "-m",
            model_name,
        ]
        await self._run_subprocess(cmd)
        return output_segmentation_path

    @staticmethod
    async def _run_subprocess(cmd: list[str]) -> None:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        _, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(f"{cmd[0]} failed: {stderr.decode()}")
