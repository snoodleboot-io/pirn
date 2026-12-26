"""``LesionSegmenter`` — lesion-segmentation model inference.

Runs the ``nnUNet_predict`` CLI. nnU-Net takes folders, so the input volume
is copied into a temporary input folder as ``case_0000.nii.gz`` (nnU-Net's
``<case>_<4-digit channel>.nii.gz`` naming), ``nnUNet_predict`` is run with
``-i`` and ``-o`` pointing at temporary folders and ``model_name`` as ``-m``,
and the resulting ``case.nii.gz`` is moved to ``output_segmentation_path``.
Requires the nnU-Net ``nnUNet_predict`` executable on ``PATH``; a non-zero
exit status raises ``RuntimeError``, as does a run that writes no output.

The folder and file naming above follows nnU-Net v1 conventions and is not
documented anywhere in this repository; it has not been run against a real
nnU-Net install. ``model_name`` is passed to ``-m`` unchanged (v1 expects a
configuration such as ``3d_fullres`` there and also needs a ``-t`` task
argument, which this knot does not supply).

Algorithm:
    1. Receive nifti_path, model_name, and output_segmentation_path strings.
    2. Validate all are non-empty strings and nifti_path ends in ``.nii.gz``.
    3. Stage the input as ``case_0000.nii.gz`` in a temporary input folder.
    4. Run nnUNet_predict over the input folder into a temporary output folder.
    5. Move ``case.nii.gz`` from the output folder to output_segmentation_path.

References:
    - Isensee et al. (2021) nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation.
    - MONAI: https://monai.io/
"""

from __future__ import annotations

import asyncio
import shutil
import tempfile
from pathlib import Path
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
            ValueError: If any argument is empty or not a non-empty string, or nifti_path
                does not end in ``.nii.gz``.
            RuntimeError: If nnUNet_predict fails or writes no output.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("model_name", model_name),
            ("output_segmentation_path", output_segmentation_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"LesionSegmenter: {label} must be a non-empty string")
        if not nifti_path.endswith(".nii.gz"):
            raise ValueError("LesionSegmenter: nifti_path must end in .nii.gz")
        with tempfile.TemporaryDirectory(prefix="lesion_segmenter_") as work_dir:
            input_dir = Path(work_dir) / "in"
            output_dir = Path(work_dir) / "out"
            await asyncio.to_thread(self._stage_input, nifti_path, input_dir, output_dir)
            cmd = [
                "nnUNet_predict",
                "-i",
                str(input_dir),
                "-o",
                str(output_dir),
                "-m",
                model_name,
            ]
            await self._run_subprocess(cmd)
            produced = output_dir / "case.nii.gz"
            if not await asyncio.to_thread(produced.is_file):
                raise RuntimeError("LesionSegmenter: nnUNet_predict wrote no case.nii.gz")
            await asyncio.to_thread(shutil.move, str(produced), output_segmentation_path)
        return output_segmentation_path

    @staticmethod
    def _stage_input(nifti_path: str, input_dir: Path, output_dir: Path) -> None:
        input_dir.mkdir()
        output_dir.mkdir()
        shutil.copyfile(nifti_path, input_dir / "case_0000.nii.gz")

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
