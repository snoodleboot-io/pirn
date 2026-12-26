"""``CNVDetector`` — copy-number-variant detector.

Not implemented yet. It will compute binned read depth, segment it and call
copy-number variants (CNVkit / GATK gCNV). ``process()`` validates its
inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - CNVkit: https://cnvkit.readthedocs.io/
    - GATK gCNV: https://gatk.broadinstitute.org/hc/en-us/articles/360035890311
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class CNVDetector(Knot):
    """Detect copy-number variants from a coverage track. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        bam_path: Knot | str,
        reference_path: Knot | str,
        sample_id: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            bam_path=bam_path,
            reference_path=reference_path,
            sample_id=sample_id,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        bam_path: str,
        reference_path: str,
        sample_id: str,
        **_: Any,
    ) -> tuple[Mapping[str, Any], ...]:
        """Detect copy-number variants from the BAM coverage track and return a tuple of CNV-call dicts.

        Args:
            bam_path: Non-empty path to the input BAM file.
            reference_path: Non-empty path to the reference FASTA file.
            sample_id: Non-empty sample identifier string.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any path or sample_id is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("bam_path", bam_path),
            ("reference_path", reference_path),
            ("sample_id", sample_id),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"CNVDetector: {label} must be a non-empty string")
        raise NotImplementedError(
            "CNVDetector: real implementation needs CNVkit or GATK gCNV (read-depth segmentation "
            "and CNV calling); no synthetic result is produced"
        )
