"""Unit tests for :class:`AdapterTrimmer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_health.genomics.adapter_trimmer import AdapterTrimmer

_CFG = KnotConfig(id="a")
_FASTQ = {"reads": [], "total_reads": 0}


def _make_knot() -> AdapterTrimmer:
    with Tapestry():
        src = Parameter("fq", dict, default=_FASTQ, _config=KnotConfig(id="fq"))
        return AdapterTrimmer(
            fastq=src,
            adapter_sequence="AGATCGGAA",
            min_length=20,
            quality_cutoff=20,
            _config=_CFG,
        )


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_adapter(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "adapter_sequence"):
            await knot.process(fastq=_FASTQ, adapter_sequence="", min_length=20, quality_cutoff=20)

    async def test_rejects_zero_min_length(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "min_length"):
            await knot.process(
                fastq=_FASTQ, adapter_sequence="AGATCGGAA", min_length=0, quality_cutoff=20
            )

    async def test_rejects_quality_cutoff_too_high(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "quality_cutoff"):
            await knot.process(
                fastq=_FASTQ, adapter_sequence="AGATCGGAA", min_length=20, quality_cutoff=50
            )

    async def test_rejects_negative_quality_cutoff(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "quality_cutoff"):
            await knot.process(
                fastq=_FASTQ, adapter_sequence="AGATCGGAA", min_length=20, quality_cutoff=-1
            )

    async def test_returns_dict(self) -> None:
        knot = _make_knot()
        out = await knot.process(
            fastq=_FASTQ, adapter_sequence="AGATCGGAA", min_length=20, quality_cutoff=20
        )
        assert isinstance(out, dict)
        assert "n_discarded" in out
        assert "trimmed_reads" in out
        assert "adapter_sequence" in out

    async def test_adapter_sequence_preserved(self) -> None:
        knot = _make_knot()
        out = await knot.process(
            fastq=_FASTQ, adapter_sequence="AGATCGGAA", min_length=20, quality_cutoff=20
        )
        assert out["adapter_sequence"] == "AGATCGGAA"


class TestTrimming(unittest.IsolatedAsyncioTestCase):
    async def test_cuts_adapter_and_clips_quality_with_sequence(self) -> None:
        knot = _make_knot()
        fastq = {
            "reads": [
                {"id": "r1", "sequence": "ACGTACGTACGTAGATCGGAAXX", "quality": "I" * 23},
                {"id": "r2", "sequence": "ACGTACGTACGTACGTACGTAC", "quality": "I" * 22},
                {"id": "r3", "sequence": "ACGTAGATCGGAA", "quality": "I" * 13},
            ],
            "total_reads": 3,
        }
        out = await knot.process(
            fastq=fastq, adapter_sequence="AGATCGGAA", min_length=10, quality_cutoff=0
        )
        reads = out["trimmed_reads"]
        assert [r["id"] for r in reads] == ["r1", "r2"]
        assert reads[0]["sequence"] == "ACGTACGTACGT"
        assert reads[0]["quality"] == "I" * 12
        assert reads[1]["sequence"] == "ACGTACGTACGTACGTACGTAC"
        assert out["n_discarded"] == 1
        assert out["mean_discarded_length"] == (12 + 22) / 2

    async def test_quality_cutoff_trims_low_quality_three_prime_bases(self) -> None:
        knot = _make_knot()
        fastq = {
            "reads": [{"id": "r1", "sequence": "A" * 20, "quality": "I" * 15 + "#" * 5}],
            "total_reads": 1,
        }
        out = await knot.process(
            fastq=fastq, adapter_sequence="TTTT", min_length=5, quality_cutoff=20
        )
        assert out["trimmed_reads"][0]["sequence"] == "A" * 15
        assert out["trimmed_reads"][0]["quality"] == "I" * 15

    async def test_quality_cutoff_needs_quality_strings(self) -> None:
        knot = _make_knot()
        fastq = {"reads": [{"id": "r1", "sequence": "A" * 20}], "total_reads": 1}
        with self.assertRaisesRegex(ValueError, "no 'quality' string"):
            await knot.process(
                fastq=fastq, adapter_sequence="TTTT", min_length=5, quality_cutoff=20
            )

    async def test_quality_and_sequence_length_must_match(self) -> None:
        knot = _make_knot()
        fastq = {
            "reads": [{"id": "r1", "sequence": "A" * 20, "quality": "I" * 5}],
            "total_reads": 1,
        }
        with self.assertRaisesRegex(ValueError, "lengths differ"):
            await knot.process(fastq=fastq, adapter_sequence="TTTT", min_length=5, quality_cutoff=0)
