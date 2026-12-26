"""``GenomicsSettings`` — fixed QC, trimming and alignment parameters.

Part of the ``examples.domain_formats.genomics_batch_qc`` example.
"""

from __future__ import annotations

from typing import ClassVar


class GenomicsSettings:
    """Fixed configuration shared by the knots and the synthetic read generator."""

    known_adapter: ClassVar[str] = "AGATCGGAAGAGC"
    low_quality_threshold: ClassVar[int] = 20
    min_read_length: ClassVar[int] = 20
    contigs: ClassVar[tuple[str, ...]] = ("chr1", "chr2", "chr3", "chr4", "chrX", "chrY", "chrM")
