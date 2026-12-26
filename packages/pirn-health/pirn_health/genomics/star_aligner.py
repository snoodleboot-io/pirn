"""``STARAligner`` — STAR splice-aware aligner for RNA-seq.

Not implemented yet. It will align the reads with ``STAR`` and return the
path of the BAM STAR actually writes. ``process()`` validates its inputs and
then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Dobin et al. (2013) STAR: ultrafast universal RNA-seq aligner.
    - STAR: https://github.com/alexdobin/STAR
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class STARAligner(Knot):
    """Align RNA-seq reads with STAR and emit a BAM path. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        fastq_path: Knot | str,
        genome_dir: Knot | str,
        output_bam_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            fastq_path=fastq_path,
            genome_dir=genome_dir,
            output_bam_path=output_bam_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        fastq_path: str,
        genome_dir: str,
        output_bam_path: str,
        **_: Any,
    ) -> str:
        """Align RNA-seq reads with STAR using the configured genome directory and return the output BAM path.

        Args:
            fastq_path: Non-empty path to the input FASTQ file.
            genome_dir: Non-empty path to the STAR genome directory.
            output_bam_path: Non-empty path for the output BAM file.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If any argument is not a string.
            ValueError: If any argument is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("fastq_path", fastq_path),
            ("genome_dir", genome_dir),
            ("output_bam_path", output_bam_path),
        ):
            if not isinstance(value, str):
                raise TypeError(f"STARAligner: {label} must be a string")
            if not value:
                raise ValueError(f"STARAligner: {label} must be non-empty")
        raise NotImplementedError(
            "STARAligner: real implementation needs 'STAR' alignment and returning the BAM STAR "
            "actually writes (<prefix>Aligned.sortedByCoord.out.bam); no synthetic result is "
            "produced"
        )
