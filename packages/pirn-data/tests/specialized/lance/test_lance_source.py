"""Tests for :class:`LanceSource`."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("pyarrow") is None:
    raise unittest.SkipTest("pyarrow not installed")

# The parent check comes first: find_spec of a dotted name raises when the parent is absent.
if importlib.util.find_spec("lance") is None or importlib.util.find_spec("lance.dataset") is None:
    raise unittest.SkipTest("lance not installed")

import tempfile
from pathlib import Path

import pyarrow as pa
from lance.dataset import write_dataset
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_data.specialized.lance.lance_dataset import LanceDataset
from pirn_data.specialized.lance.lance_source import LanceSource


class TestLanceSourceConstruction(unittest.TestCase):
    def test_accepts_non_empty_path(self) -> None:
        src = LanceSource(path="/tmp/x.lance", _config=KnotConfig(id="src"))
        self.assertIsInstance(src, LanceSource)


class TestLanceSourceProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_empty_path(self) -> None:
        src = LanceSource(path="placeholder", _config=KnotConfig(id="src"))
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await src.process(path="")

    async def test_rejects_non_string_path(self) -> None:
        src = LanceSource(path="placeholder", _config=KnotConfig(id="src"))
        with self.assertRaisesRegex(ValueError, "non-empty"):
            await src.process(path=123)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: exercises the path type guard

    async def test_reads_lance_dataset_from_disk(self) -> None:
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        path = str(Path(tmp_dir.name) / "ds.lance")

        table = pa.table({"id": [1, 2, 3], "name": ["a", "b", "c"]})
        write_dataset(table, path)

        with Tapestry() as t:
            LanceSource(path=path, _config=KnotConfig(id="src"))
        result = await t.run(RunRequest())

        emitted = result.outputs["src"]
        assert isinstance(emitted, LanceDataset)
        assert emitted.source_uri == path
        assert emitted.dataset.to_table().num_rows == 3
