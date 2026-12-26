"""``BWAAligner`` — BWA-MEM read aligner.

Not implemented yet. It will align the reads with ``bwa mem`` and write a
BAM (``samtools view``) to ``output_bam_path``. ``process()`` validates its
inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - BWA: https://bio-bwa.sourceforge.net/
    - Li & Durbin (2010) Fast and accurate long-read alignment with Burrows-Wheeler Aligner.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class BWAAligner(Knot):
    """Align reads in ``fastq_path`` to ``reference_path`` and emit BAM. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        fastq_path: Knot | str,
        reference_path: Knot | str,
        output_bam_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            fastq_path=fastq_path,
            reference_path=reference_path,
            output_bam_path=output_bam_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        fastq_path: str,
        reference_path: str,
        output_bam_path: str,
        **_: Any,
    ) -> str:
        """Align the FASTQ reads to the reference genome using BWA-MEM and return the output BAM path.

        Args:
            fastq_path: Non-empty path to the input FASTQ file.
            reference_path: Non-empty path to the reference FASTA file.
            output_bam_path: Non-empty path for the output BAM file.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If any path is not a string.
            ValueError: If any path is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("fastq_path", fastq_path),
            ("reference_path", reference_path),
            ("output_bam_path", output_bam_path),
        ):
            if not isinstance(value, str):
                raise TypeError(f"BWAAligner: {label} must be a string")
            if not value:
                raise ValueError(f"BWAAligner: {label} must be non-empty")
        raise NotImplementedError(
            "BWAAligner: real implementation needs 'bwa mem' piped through 'samtools' to write "
            "the BAM at output_bam_path (the SAM stream is currently discarded); no synthetic "
            "result is produced"
        )
