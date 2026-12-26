"""Unit tests for :class:`FastqQualityController`."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pirn.core.knot_config import KnotConfig

from pirn_health.genomics.fastq_quality_controller import FastqQualityController
from pirn_health.types.genomics_record import GenomicsRecord

_CFG = KnotConfig(id="q")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> FastqQualityController:
        return FastqQualityController(fastq_path="x.fq", sample_id="S1", _config=_CFG)

    async def test_rejects_non_string_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "fastq_path"):
            await knot.process(fastq_path=42, sample_id="S1")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_rejects_empty_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(fastq_path="", sample_id="S1")

    async def test_rejects_empty_sample(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(fastq_path="x.fq", sample_id="")

    async def test_mean_phred_from_file(self) -> None:
        knot = self._make_knot()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reads.fq"
            # "I" is Phred 40 and "5" is Phred 20: mean over 8 bases is 30.
            path.write_text("@r1\nACGT\n+\nIIII\n@r2\nACGT\n+\n5555\n")
            out = await knot.process(fastq_path=str(path), sample_id="S1")
        assert isinstance(out, GenomicsRecord)
        assert out.sample_id == "S1"
        assert out.quality_score == 30.0

    async def test_missing_file_raises(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(FileNotFoundError):
            await knot.process(fastq_path="/nonexistent/reads.fq", sample_id="S1")

    async def test_file_without_bases_raises(self) -> None:
        knot = self._make_knot()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "empty.fq"
            path.write_text("")
            with self.assertRaisesRegex(ValueError, "no quality values"):
                await knot.process(fastq_path=str(path), sample_id="S1")
