"""Unit tests for :class:`PathwayEnricher`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.genomics.pathway_enricher import PathwayEnricher

_CFG = KnotConfig(id="p")


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(self) -> PathwayEnricher:
        return PathwayEnricher(ranked_genes=["G1"], gene_set_db="kegg", _config=_CFG)

    async def test_rejects_non_sequence(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "ranked_genes"):
            await knot.process(ranked_genes=42, gene_set_db="kegg")  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_string_gene(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(TypeError, "string"):
            await knot.process(ranked_genes=[1], gene_set_db="kegg")  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_rejects_empty_db(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await knot.process(ranked_genes=[], gene_set_db="")

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(NotImplementedError, "PathwayEnricher"):
            await knot.process(ranked_genes=["G1"], gene_set_db="kegg")
