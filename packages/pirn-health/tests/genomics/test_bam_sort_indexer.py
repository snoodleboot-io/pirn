"""Unit tests for :class:`BAMSortIndexer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_health.genomics.bam_sort_indexer import BAMSortIndexer

_CFG = KnotConfig(id="b")


def _make_knot() -> BAMSortIndexer:
    with Tapestry():
        src = Parameter("bp", str, default="in.bam", _config=KnotConfig(id="bp"))
        return BAMSortIndexer(bam_path=src, sort_by="coordinate", threads=4, _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_invalid_sort_by(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "sort_by"):
            await knot.process(bam_path="in.bam", sort_by="position", threads=4)

    async def test_rejects_zero_threads(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(ValueError, "threads"):
            await knot.process(bam_path="in.bam", sort_by="coordinate", threads=0)

    async def test_raises_not_implemented_for_valid_input(self) -> None:
        knot = _make_knot()
        with self.assertRaisesRegex(NotImplementedError, "BAMSortIndexer"):
            await knot.process(bam_path="in.bam", sort_by="coordinate", threads=4)
