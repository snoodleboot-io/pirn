"""``BAMSortIndexer`` — sort and index a BAM file by coordinate or read name.

Not implemented yet. It will sort the BAM in the requested order with
``samtools sort`` and index coordinate-sorted output with ``samtools
index``, returning the paths of the files actually written. ``process()``
validates its inputs and then raises ``NotImplementedError``; no synthetic
result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - samtools sort: https://www.htslib.org/doc/samtools-sort.html
    - samtools index: https://www.htslib.org/doc/samtools-index.html
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class BAMSortIndexer(Knot):
    """Sort and index a BAM file by coordinate or read name. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        bam_path: Knot | str,
        sort_by: Knot | str,
        threads: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            bam_path=bam_path,
            sort_by=sort_by,
            threads=threads,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        bam_path: str,
        sort_by: str,
        threads: int,
        **_: Any,
    ) -> dict[str, Any]:
        """Sort and index the BAM file and return paths to sorted BAM and index.

        Args:
            bam_path: Non-empty file path to the input BAM file.
            sort_by: Sort order; one of 'coordinate', 'name'.
            threads: Positive integer number of threads for sorting.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If bam_path is not a non-empty string.
            ValueError: If sort_by is invalid or threads is non-positive.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(sort_by, str) or sort_by not in {"coordinate", "name"}:
            raise ValueError("BAMSortIndexer: sort_by must be one of ['coordinate', 'name']")
        if not isinstance(threads, int) or threads <= 0:
            raise ValueError("BAMSortIndexer: threads must be > 0")
        if not isinstance(bam_path, str) or not bam_path:
            raise TypeError("BAMSortIndexer: bam_path must be a non-empty string")
        raise NotImplementedError(
            "BAMSortIndexer: real implementation needs 'samtools sort' and 'samtools index' "
            "(htslib) run on the BAM, returning the files written; no synthetic result is "
            "produced"
        )
