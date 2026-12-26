"""``LesionSegmenter`` — lesion-segmentation inference with a trained nnU-Net v2 model.

Runs ``nnUNetv2_predict -i <input folder> -o <output folder> -d <dataset> -c
<configuration>``. nnU-Net takes folders, so the input volume is copied into a
temporary input folder as ``case_0000.nii.gz`` (inference input naming
``{CASE_IDENTIFIER}_{XXXX}.{FILE_ENDING}``, with ``0000`` the single channel), and
the prediction nnU-Net writes as ``case.nii.gz`` (``{CASE_IDENTIFIER}.nii.gz``,
the channel suffix omitted) is moved to ``output_segmentation_path``. nnU-Net uses
its default five-fold ensemble for the trained dataset and configuration.

Requires the nnU-Net v2 ``nnUNetv2_predict`` executable on ``PATH`` and the trained
model under ``nnUNet_results``; a non-zero exit status raises ``RuntimeError``, as
does a run that writes no output. The input must have the file ending the model
was trained with; this knot accepts ``.nii.gz``.

Algorithm:
    1. Receive nifti_path, dataset, configuration and output_segmentation_path strings.
    2. Validate all are non-empty strings and nifti_path ends in ``.nii.gz``.
    3. Stage the input as ``case_0000.nii.gz`` in a temporary input folder.
    4. Run nnUNetv2_predict over the input folder into a temporary output folder.
    5. Move ``case.nii.gz`` from the output folder to output_segmentation_path.

References:
    - Isensee et al. (2021) nnU-Net: a self-configuring method for deep learning-based biomedical image segmentation.
    - nnU-Net inference: https://github.com/MIC-DKFZ/nnUNet/blob/master/documentation/how_to_use_nnunet.md
    - nnU-Net inference data format: https://github.com/MIC-DKFZ/nnUNet/blob/master/documentation/dataset_format_inference.md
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
        dataset: Knot | str,
        configuration: Knot | str,
        output_segmentation_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            nifti_path=nifti_path,
            dataset=dataset,
            configuration=configuration,
            output_segmentation_path=output_segmentation_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        nifti_path: str,
        dataset: str,
        configuration: str,
        output_segmentation_path: str,
        **_: Any,
    ) -> str:
        """Run the trained nnU-Net v2 model on the NIfTI input and return the segmentation output path.

        Args:
            nifti_path: Non-empty path to the input NIfTI file.
            dataset: Trained nnU-Net dataset name or id (``-d``), e.g. ``Dataset004_Hippocampus`` or ``4``.
            configuration: Trained nnU-Net configuration (``-c``), e.g. ``3d_fullres``.
            output_segmentation_path: Non-empty path for the segmentation output.

        Returns:
            Path string for the lesion segmentation output file.

        Raises:
            ValueError: If any argument is empty or not a non-empty string, or nifti_path
                does not end in ``.nii.gz``.
            RuntimeError: If nnUNetv2_predict fails or writes no output.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("dataset", dataset),
            ("configuration", configuration),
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
                "nnUNetv2_predict",
                "-i",
                str(input_dir),
                "-o",
                str(output_dir),
                "-d",
                dataset,
                "-c",
                configuration,
            ]
            await self._run_subprocess(cmd)
            produced = output_dir / "case.nii.gz"
            if not await asyncio.to_thread(produced.is_file):
                raise RuntimeError("LesionSegmenter: nnUNetv2_predict wrote no case.nii.gz")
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
