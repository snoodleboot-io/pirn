"""Unit tests for :class:`SnomedCTNormalizer`."""

from __future__ import annotations

import unittest

from pirn.core.knot_config import KnotConfig

from pirn_health.clinical.snomed_ct_normalizer import (
    SnomedCTNormalizer,
)

_CFG = KnotConfig(id="n")
_KNOT = SnomedCTNormalizer(codes=[], mapping={}, _config=_CFG)


class TestProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_sequence(self) -> None:
        with self.assertRaisesRegex(TypeError, "codes"):
            await _KNOT.process(codes=42, mapping={})  # pyright: ignore[reportArgumentType]  # scalar where a sequence is required on purpose

    async def test_rejects_non_mapping(self) -> None:
        with self.assertRaisesRegex(TypeError, "mapping"):
            await _KNOT.process(codes=[], mapping=42)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the mapping type check

    async def test_rejects_non_string_code(self) -> None:
        with self.assertRaisesRegex(TypeError, "string"):
            await _KNOT.process(codes=[1], mapping={})  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the string type check

    async def test_maps_codes_to_snomed(self) -> None:
        out = await _KNOT.process(codes=["E11.9"], mapping={"E11.9": "44054006"})
        assert isinstance(out, tuple)
        assert out == ("44054006",)

    async def test_unmapped_name_yields_none(self) -> None:
        out = await _KNOT.process(codes=["E11.9", "Z99"], mapping={"E11.9": "44054006"})
        assert out == ("44054006", None)
