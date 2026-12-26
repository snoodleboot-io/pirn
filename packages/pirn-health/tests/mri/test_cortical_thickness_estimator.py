"""Unit tests for :class:`CorticalThicknessEstimator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.mri.cortical_thickness_estimator import CorticalThicknessEstimator

_CFG = KnotConfig(id="c")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> CorticalThicknessEstimator:
        return CorticalThicknessEstimator(t1_nifti_path="x", regions=["frontal"], _config=_CFG)

    async def test_rejects_empty_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(t1_nifti_path="", regions=[])

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "regions"):
            await knot.process(t1_nifti_path="x", regions=42)  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_string_region(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "string"):
            await knot.process(t1_nifti_path="x", regions=[1])  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_raises_not_implemented_for_valid_input(self) -> None:

        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "CorticalThicknessEstimator"):
            await knot.process(t1_nifti_path="x", regions=["frontal", "parietal"])
