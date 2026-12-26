"""Tests for :class:`RxCuiDeduplicator`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.clinical.rx_cui_deduplicator import RxCuiDeduplicator


class TestDedupRxCUIsConstruction(unittest.TestCase):
    def test_construction(self) -> None:
        knot = RxCuiDeduplicator(
            rxcuis=("123", "456"),
            _config=KnotConfig(id="dedup"),
        )
        self.assertIsInstance(knot, RxCuiDeduplicator)


class TestDedupRxCUIsProcess(unittest.IsolatedAsyncioTestCase):
    async def test_deduplicates_rxcuis(self) -> None:
        knot = RxCuiDeduplicator(
            rxcuis=("123",),
            _config=KnotConfig(id="dedup"),
        )
        result = await knot.process(rxcuis=("123", "456", "123", "789"), **{})
        self.assertEqual(result, ("123", "456", "789"))

    async def test_preserves_order(self) -> None:
        knot = RxCuiDeduplicator(
            rxcuis=("a",),
            _config=KnotConfig(id="dedup"),
        )
        result = await knot.process(rxcuis=("c", "a", "b", "a"), **{})
        self.assertEqual(result, ("c", "a", "b"))

    async def test_filters_empty_strings(self) -> None:
        knot = RxCuiDeduplicator(
            rxcuis=("a",),
            _config=KnotConfig(id="dedup"),
        )
        result = await knot.process(rxcuis=("a", "", "b", ""), **{})
        self.assertEqual(result, ("a", "b"))

    async def test_empty_input_returns_empty(self) -> None:
        knot = RxCuiDeduplicator(
            rxcuis=(),
            _config=KnotConfig(id="dedup"),
        )
        result = await knot.process(rxcuis=(), **{})
        self.assertEqual(result, ())

    async def test_drops_unmapped_none_entries(self) -> None:
        knot = RxCuiDeduplicator(rxcuis=("a",), _config=KnotConfig(id="dedup"))
        result = await knot.process(rxcuis=("a", None, "b"), **{})
        self.assertEqual(result, ("a", "b"))
