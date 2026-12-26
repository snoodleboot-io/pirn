"""``PharmacogenomicScorer`` — score pharmacogenomic variants and predict drug metabolism phenotype.

Not implemented yet. It will assign star alleles per gene, apply CPIC or
DPWG activity scores to predict metabolizer phenotypes and emit dosing
recommendations. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - CPIC: https://cpicpgx.org/
    - DPWG: https://www.pharmgkb.org/page/dpwg
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class PharmacogenomicScorer(Knot):
    """Score pharmacogenomic variants and predict drug metabolism phenotype. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        variants: Knot | list[dict[str, Any]],
        gene_panel: Knot | Sequence[str] = ("CYP2D6", "CYP2C19", "CYP2C9", "DPYD", "TPMT"),
        guideline: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            variants=variants,
            gene_panel=gene_panel,
            guideline=guideline,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        variants: list[dict[str, Any]],
        gene_panel: Sequence[str],
        guideline: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Score variants and return phenotype calls and drug recommendations.

        Args:
            variants: List of dicts each with ``gene``, ``variant_id``, and ``zygosity``.
            gene_panel: Non-empty sequence of gene name strings to score.
            guideline: One of cpic or dpwg.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If guideline is invalid or gene_panel is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(guideline, str) or guideline not in {"cpic", "dpwg"}:
            raise ValueError("PharmacogenomicScorer: guideline must be one of ['cpic', 'dpwg']")
        if not gene_panel:
            raise ValueError("PharmacogenomicScorer: gene_panel must be non-empty")
        raise NotImplementedError(
            "PharmacogenomicScorer: real implementation needs CPIC / DPWG allele-function and "
            "phenotype tables (star-allele calling and activity scores); no synthetic result is "
            "produced"
        )
