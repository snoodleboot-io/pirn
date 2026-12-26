"""``PathwayEnricher`` — GSEA-style pathway enrichment.

Not implemented yet. It will run GSEA-style pathway enrichment on the ranked
genes (GSEA / fgsea / Enrichr). ``process()`` validates its inputs and then
raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Subramanian et al. (2005) Gene set enrichment analysis.
    - fgsea: https://bioconductor.org/packages/fgsea/
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class PathwayEnricher(Knot):
    """Run pathway enrichment over a ranked gene list. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        ranked_genes: Knot | Sequence[str],
        gene_set_db: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            ranked_genes=ranked_genes,
            gene_set_db=gene_set_db,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        ranked_genes: Sequence[str],
        gene_set_db: str,
        **_: Any,
    ) -> Mapping[str, Mapping[str, float]]:
        """Run pathway enrichment on the ranked gene list against the gene-set database and return pathway-to-stats mapping.

        Args:
            ranked_genes: List or tuple of gene identifier strings in rank order.
            gene_set_db: Non-empty name of the gene-set database to query.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If ranked_genes is not list/tuple or contains non-strings.
            ValueError: If gene_set_db is empty.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(ranked_genes, (list, tuple)):
            raise TypeError("PathwayEnricher: ranked_genes must be list/tuple")
        for gene in ranked_genes:
            if not isinstance(gene, str):
                raise TypeError("PathwayEnricher: every gene must be a string")
        if not isinstance(gene_set_db, str) or not gene_set_db:
            raise ValueError("PathwayEnricher: gene_set_db must be a non-empty string")
        raise NotImplementedError(
            "PathwayEnricher: real implementation needs GSEA, fgsea or Enrichr (for example "
            "gseapy) and the named gene-set database; no synthetic result is produced"
        )
