"""``Bowtie2Aligner`` — Bowtie2 read aligner.

Not implemented yet. It will align the reads with ``bowtie2`` and write a
sorted BAM (``samtools view``/``sort``) to ``output_bam_path``.
``process()`` validates its inputs and then raises ``NotImplementedError``;
no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Bowtie2: https://bowtie-bio.sourceforge.net/bowtie2/manual.shtml
    - Langmead & Salzberg (2012) Fast gapped-read alignment with Bowtie 2.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class Bowtie2Aligner(Knot):
    """Align reads with Bowtie2 and emit a BAM path. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        fastq_path: Knot | str,
        index_prefix: Knot | str,
        output_bam_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            fastq_path=fastq_path,
            index_prefix=index_prefix,
            output_bam_path=output_bam_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        fastq_path: str,
        index_prefix: str,
        output_bam_path: str,
        **_: Any,
    ) -> str:
        """Align the FASTQ reads to the Bowtie2 index and return the output BAM path.

        Args:
            fastq_path: Non-empty path to the input FASTQ file.
            index_prefix: Non-empty path prefix for the Bowtie2 index.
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
            ("index_prefix", index_prefix),
            ("output_bam_path", output_bam_path),
        ):
            if not isinstance(value, str):
                raise TypeError(f"Bowtie2Aligner: {label} must be a string")
            if not value:
                raise ValueError(f"Bowtie2Aligner: {label} must be non-empty")
        raise NotImplementedError(
            "Bowtie2Aligner: real implementation needs 'bowtie2' piped through 'samtools' to "
            "write the BAM at output_bam_path (the SAM stream is currently discarded); no "
            "synthetic result is produced"
        )
