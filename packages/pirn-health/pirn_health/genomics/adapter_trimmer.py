"""``AdapterTrimmer`` — trim sequencing adapters from FASTQ reads.

Trims low-quality 3' bases and exact-match adapter sequences from FASTQ read
dicts, clipping each read's quality string together with its sequence, and
drops reads shorter than ``min_length``. Adapter matching is exact: no
mismatches and no partial adapter at the 3' end.

Algorithm:
    1. Receive a FASTQ dict, adapter_sequence string, min_length int, and quality_cutoff int.
    2. Validate types and that adapter_sequence is non-empty, min_length > 0, quality_cutoff in [0, 40].
    3. For each read, trim low-quality 3' bases (cutadapt-style, Phred+33) and then cut at the
       first occurrence of the adapter sequence, clipping the quality string with the sequence.
    4. Discard reads shorter than min_length after trimming.
    5. Return trimming statistics and the trimmed reads.

References:
    - Trimmomatic: http://www.usadellab.org/cms/?page=trimmomatic
    - Cutadapt: https://cutadapt.readthedocs.io/
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class AdapterTrimmer(Knot):
    """Trim sequencing adapters from FASTQ reads."""

    def __init__(
        self,
        *,
        fastq: Knot | dict[str, Any],
        adapter_sequence: Knot | str,
        min_length: Knot | int,
        quality_cutoff: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            fastq=fastq,
            adapter_sequence=adapter_sequence,
            min_length=min_length,
            quality_cutoff=quality_cutoff,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        fastq: dict[str, Any],
        adapter_sequence: str,
        min_length: int,
        quality_cutoff: int,
        **_: Any,
    ) -> dict[str, Any]:
        """Trim adapters from FASTQ reads using the configured adapter sequence.

        Args:
            fastq: Dict with ``reads`` (list of dicts with id/sequence/quality)
                and ``total_reads`` (int).
            adapter_sequence: Non-empty adapter sequence string to trim.
            min_length: Minimum read length after trimming (positive int).
            quality_cutoff: Quality score cutoff in [0, 40].

        Returns:
            Dict with ``trimmed_reads`` (sequence and quality clipped together),
            ``n_discarded`` (reads discarded for falling below ``min_length``),
            ``mean_discarded_length``, and ``adapter_sequence``.

        Raises:
            TypeError: If fastq is not a dict.
            ValueError: If adapter_sequence is empty, min_length <= 0, quality_cutoff out of range,
                a read's quality string is missing (with quality_cutoff > 0) or differs in length
                from its sequence.
        """
        if not isinstance(adapter_sequence, str) or not adapter_sequence:
            raise ValueError("AdapterTrimmer: adapter_sequence must be non-empty")
        if not isinstance(min_length, int) or min_length <= 0:
            raise ValueError("AdapterTrimmer: min_length must be > 0")
        if not isinstance(quality_cutoff, int) or not (0 <= quality_cutoff <= 40):
            raise ValueError("AdapterTrimmer: quality_cutoff must be in [0, 40]")
        if not isinstance(fastq, dict):
            raise TypeError("AdapterTrimmer: fastq must be a dict")
        reads: list[dict[str, Any]] = fastq.get("reads", [])
        trimmed: list[dict[str, Any]] = []
        for read_index, read in enumerate(reads):
            seq: str = read.get("sequence", "")
            qual: str | None = read.get("quality")
            if qual is None:
                if quality_cutoff > 0:
                    raise ValueError(
                        f"AdapterTrimmer: reads[{read_index}] has no 'quality' string to apply "
                        f"quality_cutoff={quality_cutoff}"
                    )
            elif len(qual) != len(seq):
                raise ValueError(
                    f"AdapterTrimmer: reads[{read_index}] quality and sequence lengths differ"
                )
            keep = len(seq)
            if qual is not None and quality_cutoff > 0:
                keep = self._quality_trim_end(qual, quality_cutoff)
            idx = seq.find(adapter_sequence, 0, keep)
            if idx != -1:
                keep = idx
            if keep >= min_length:
                clipped = {**read, "sequence": seq[:keep]}
                if qual is not None:
                    clipped["quality"] = qual[:keep]
                trimmed.append(clipped)
        lengths = [len(r["sequence"]) for r in trimmed] if trimmed else [0]
        mean_len = sum(lengths) / len(lengths)
        return {
            "trimmed_reads": trimmed,
            "n_discarded": len(reads) - len(trimmed),
            "mean_discarded_length": mean_len,
            "adapter_sequence": adapter_sequence,
        }

    @staticmethod
    def _quality_trim_end(quality: str, cutoff: int) -> int:
        """Return the length to keep after cutadapt-style 3' quality trimming (Phred+33)."""
        running = 0
        best = 0
        keep = len(quality)
        for position in range(len(quality) - 1, -1, -1):
            running += cutoff - (ord(quality[position]) - 33)
            if running < 0:
                break
            if running > best:
                best = running
                keep = position
        return keep
