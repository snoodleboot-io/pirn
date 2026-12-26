"""Unit tests for :class:`RegionOfInterestExtractor`."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("nibabel") is None:
    raise unittest.SkipTest("nibabel not installed")

from collections.abc import Mapping
from unittest.mock import MagicMock, patch

import numpy as np
from pirn.core.knot_config import KnotConfig
from pirn.core.optional_dependency import OptionalDependency

from pirn_health.mri.region_of_interest_extractor import RegionOfInterestExtractor

_CFG = KnotConfig(id="r")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> RegionOfInterestExtractor:
        return RegionOfInterestExtractor(
            nifti_path="x.nii", atlas_label_path="a.nii", roi_labels=[1, 2], _config=_CFG
        )

    def _mock_nib(self) -> MagicMock:
        intensity = np.array([[[1.0, 2.0], [3.0, 4.0]]])
        labels = np.array([[[1, 2], [1, 2]]])
        mock_img = MagicMock()
        mock_img.get_fdata.return_value = intensity
        mock_atlas = MagicMock()
        mock_atlas.get_fdata.return_value = labels
        mock_nib = MagicMock()
        mock_nib.load.side_effect = [mock_img, mock_atlas]
        return mock_nib

    async def test_rejects_empty_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(nifti_path="", atlas_label_path="a", roi_labels=[])

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "roi_labels"):
            await knot.process(nifti_path="x", atlas_label_path="a", roi_labels=42)  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_int_label(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "int"):
            await knot.process(nifti_path="x", atlas_label_path="a", roi_labels=["x"])  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the type guard

    async def test_returns_mapping(self) -> None:
        knot = self._make_knot()
        mock_nib = self._mock_nib()
        with patch.object(
            OptionalDependency,
            "require",
            side_effect=lambda module, **_: {"nibabel": mock_nib}[module],
        ):
            out = await knot.process(
                nifti_path="x.nii", atlas_label_path="a.nii", roi_labels=[1, 2]
            )
        assert isinstance(out, Mapping)
        assert set(out.keys()) == {1, 2}


class TestMissingLabel(unittest.IsolatedAsyncioTestCase):
    async def test_label_without_voxels_raises(self) -> None:
        knot = RegionOfInterestExtractor(
            nifti_path="x.nii", atlas_label_path="a.nii", roi_labels=[9], _config=_CFG
        )
        mock_img = MagicMock()
        mock_img.get_fdata.return_value = np.array([[[1.0, 2.0], [3.0, 4.0]]])
        mock_atlas = MagicMock()
        mock_atlas.get_fdata.return_value = np.array([[[1, 2], [1, 2]]])
        mock_nib = MagicMock()
        mock_nib.load.side_effect = [mock_img, mock_atlas]
        with patch.object(
            OptionalDependency,
            "require",
            side_effect=lambda module, **_: {"nibabel": mock_nib}[module],
        ):
            with self.assertRaisesRegex(ValueError, "label 9 has no voxels"):
                await knot.process(nifti_path="x.nii", atlas_label_path="a.nii", roi_labels=[9])
