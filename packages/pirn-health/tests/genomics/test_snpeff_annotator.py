"""Unit tests for :class:`SnpEffAnnotator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.genomics.snpeff_annotator import SnpEffAnnotator

_CFG = KnotConfig(id="a")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> SnpEffAnnotator:
        return SnpEffAnnotator(
            vcf_path="in.vcf",
            genome_db="GRCh38",
            output_vcf_path="out.vcf",
            _config=_CFG,
        )

    async def test_rejects_non_string(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "vcf_path"):
            await knot.process(vcf_path=42, genome_db="GRCh38", output_vcf_path="out")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_rejects_empty(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(vcf_path="", genome_db="GRCh38", output_vcf_path="out")

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "SnpEffAnnotator"):
            await knot.process(vcf_path="in.vcf", genome_db="GRCh38", output_vcf_path="out.vcf")
