"""Unit tests for :class:`LesionSegmenter`."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pirn.core.knot_config import KnotConfig

from pirn_health.mri.lesion_segmenter import LesionSegmenter

_CFG = KnotConfig(id="s")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> LesionSegmenter:
        return LesionSegmenter(
            nifti_path="in.nii.gz",
            dataset="Dataset004_Hippocampus",
            configuration="3d_fullres",
            output_segmentation_path="seg.nii.gz",
            _config=_CFG,
        )

    async def test_rejects_empty_dataset_and_configuration(self) -> None:
        knot = self._make_knot()
        for dataset, configuration in (("", "3d_fullres"), ("Dataset004_Hippocampus", "")):
            with self.assertRaisesRegex(ValueError, "non-empty"):
                await knot.process(
                    nifti_path="in.nii.gz",
                    dataset=dataset,
                    configuration=configuration,
                    output_segmentation_path="out.nii.gz",
                )

    async def test_rejects_empty(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(
                nifti_path="", dataset="d", configuration="c", output_segmentation_path="out"
            )

    async def test_rejects_uncompressed_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, r"\.nii\.gz"):
            await knot.process(
                nifti_path="in.nii",
                dataset="d",
                configuration="c",
                output_segmentation_path="out.nii.gz",
            )

    async def test_stages_input_folder_and_collects_output(self) -> None:
        knot = self._make_knot()
        seen: dict[str, Any] = {}
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.nii.gz"
            source.write_bytes(b"volume")
            target = Path(tmp) / "result" / "seg.nii.gz"
            target.parent.mkdir()

            async def fake_run(cmd: list[str]) -> None:
                seen["cmd"] = cmd
                input_dir, output_dir = Path(cmd[2]), Path(cmd[4])
                seen["inputs"] = sorted(p.name for p in input_dir.iterdir())
                seen["input_bytes"] = (input_dir / "case_0000.nii.gz").read_bytes()
                (output_dir / "case.nii.gz").write_bytes(b"mask")

            with patch.object(LesionSegmenter, "_run_subprocess", staticmethod(fake_run)):
                out = await knot.process(
                    nifti_path=str(source),
                    dataset="Dataset004_Hippocampus",
                    configuration="3d_fullres",
                    output_segmentation_path=str(target),
                )
            assert out == str(target)
            assert target.read_bytes() == b"mask"
        cmd = seen["cmd"]
        assert [cmd[0], cmd[1], cmd[3], *cmd[5:]] == [
            "nnUNetv2_predict",
            "-i",
            "-o",
            "-d",
            "Dataset004_Hippocampus",
            "-c",
            "3d_fullres",
        ]
        assert seen["inputs"] == ["case_0000.nii.gz"]
        assert seen["input_bytes"] == b"volume"

    async def test_raises_when_no_output_written(self) -> None:
        knot = self._make_knot()
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "scan.nii.gz"
            source.write_bytes(b"volume")

            async def fake_run(cmd: list[str]) -> None:
                return None

            with patch.object(LesionSegmenter, "_run_subprocess", staticmethod(fake_run)):
                with self.assertRaisesRegex(RuntimeError, "wrote no case.nii.gz"):
                    await knot.process(
                        nifti_path=str(source),
                        dataset="d",
                        configuration="c",
                        output_segmentation_path=str(Path(tmp) / "seg.nii.gz"),
                    )
