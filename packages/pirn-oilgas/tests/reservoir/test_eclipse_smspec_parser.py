"""Unit tests for :class:`EclipseSmspecParser`."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from pirn.core.knot_config import KnotConfig

from pirn_oilgas.reservoir.eclipse_smspec_parser import EclipseSmspecParser


class TestProcess(unittest.IsolatedAsyncioTestCase):
    def _make_knot(
        self,
        smspec_path: str = "/x.smspec",
        vector_name: str = "WOPR:WELL1",
    ) -> EclipseSmspecParser:
        return EclipseSmspecParser(
            smspec_path=smspec_path,
            vector_name=vector_name,
            _config=KnotConfig(id="ep"),
        )

    async def test_rejects_empty_smspec_path(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "smspec_path"):
            await knot.process(smspec_path="", vector_name="WOPR:WELL1")

    async def test_rejects_empty_vector_name(self) -> None:
        knot = self._make_knot()
        with self.assertRaisesRegex(ValueError, "vector_name"):
            await knot.process(smspec_path="/x.smspec", vector_name="")

    async def test_raises_file_not_found(self) -> None:
        knot = self._make_knot()
        with self.assertRaises(FileNotFoundError):
            await knot.process(smspec_path="/nonexistent.smspec", vector_name="WOPR:W1")

    async def test_raises_not_implemented_for_existing_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            smspec = Path(td) / "test.smspec"
            smspec.write_bytes(b"")
            knot = self._make_knot(smspec_path=str(smspec), vector_name="WOPR:W1")
            with self.assertRaisesRegex(NotImplementedError, "EclipseSmspecParser"):
                await knot.process(smspec_path=str(smspec), vector_name="WOPR:W1")
