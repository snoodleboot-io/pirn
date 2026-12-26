"""Unit tests for :class:`NIfTIConverter`."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import patch

from pirn.core.knot_config import KnotConfig

from pirn_health.mri.nifti_converter import NIfTIConverter
from pirn_health.types.dicom_payload import DICOMPayload
from pirn_health.types.dicom_series import DICOMSeries

_CFG = KnotConfig(id="c")


class _FakeDataset:
    """Stands in for a ``pydicom.Dataset`` — only needs ``save_as``."""

    def save_as(self, dest: Any) -> None:
        Path(dest).write_bytes(b"\x00")


_PAYLOAD = DICOMPayload(metadata=DICOMSeries(), data=_FakeDataset())


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> NIfTIConverter:
        return NIfTIConverter(payload=_PAYLOAD, output_nifti_path="out.nii.gz", _config=_CFG)

    async def test_rejects_non_payload(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "DICOMPayload"):
            await knot.process(payload="x", output_nifti_path="out")  # pyright: ignore[reportArgumentType]  # wrong payload type on purpose: decoder must reject it

    async def test_rejects_empty_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(payload=_PAYLOAD, output_nifti_path="")

    async def test_rejects_unknown_extension(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, r"\.nii"):
            await knot.process(payload=_PAYLOAD, output_nifti_path="out.mgz")

    async def test_runs_dcm2niix_and_returns_written_path(self) -> None:
        knot = self._make_knot()
        with tempfile.TemporaryDirectory() as out_dir:
            target = str(Path(out_dir) / "scan.nii.gz")
            seen: list[list[str]] = []

            async def fake_run(cmd: list[str]) -> None:
                seen.append(cmd)
                Path(target).write_bytes(b"nifti")

            with patch.object(NIfTIConverter, "_run_subprocess", staticmethod(fake_run)):
                out = await knot.process(payload=_PAYLOAD, output_nifti_path=target)
        assert out == target
        assert seen[0][:5] == ["dcm2niix", "-z", "y", "-f", "scan"]
        assert seen[0][5:7] == ["-o", out_dir]

    async def test_raises_when_dcm2niix_writes_nothing(self) -> None:
        knot = self._make_knot()
        with tempfile.TemporaryDirectory() as out_dir:
            target = str(Path(out_dir) / "scan.nii.gz")

            async def fake_run(cmd: list[str]) -> None:
                return None

            with patch.object(NIfTIConverter, "_run_subprocess", staticmethod(fake_run)):
                with self.assertRaisesRegex(RuntimeError, "did not write"):
                    await knot.process(payload=_PAYLOAD, output_nifti_path=target)
