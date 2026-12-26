"""Unit tests for :class:`StructuralVariantDetector`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.genomics.structural_variant_detector import StructuralVariantDetector

_CFG = KnotConfig(id="d")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> StructuralVariantDetector:
        return StructuralVariantDetector(
            bam_path="in.bam",
            reference_path="ref.fa",
            sample_id="S1",
            _config=_CFG,
        )

    async def test_rejects_empty_bam(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(bam_path="", reference_path="ref", sample_id="S1")

    async def test_rejects_empty_sample(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(bam_path="in.bam", reference_path="ref", sample_id="")

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "StructuralVariantDetector"):
            await knot.process(bam_path="in.bam", reference_path="ref.fa", sample_id="S1")
