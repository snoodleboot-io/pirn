"""Round-trip and validation tests for :class:`RootFormat`."""

from __future__ import annotations

import importlib.util
import unittest

if importlib.util.find_spec("uproot") is None:
    raise unittest.SkipTest("uproot not installed")

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.connectors.file_formats.root_format import RootFormat
from pirn.exceptions.data_loss_error import DataLossError
from tests.unit.domains.connectors.file_formats._format_round_trip import (
    FormatRoundTrip,
)


def _make_root_payload() -> bytes:
    """Return a minimal ROOT file containing one TTree as bytes."""
    import os
    import tempfile

    import numpy as np
    import uproot

    fd, tmp = tempfile.mkstemp(suffix=".root")
    os.close(fd)
    try:
        with uproot.recreate(tmp) as f:
            f["mytree"] = {
                "x": np.array([1.0, 2.0, 3.0], dtype=np.float64),
                "y": np.array([4, 5, 6], dtype=np.int32),
            }
        with open(tmp, "rb") as fh:
            return fh.read()
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


class TestRootFormatConstruction(unittest.TestCase):
    def test_name(self) -> None:
        assert RootFormat().name == "root"

    def test_streaming_false(self) -> None:
        assert RootFormat().streaming is False

    def test_inherits_batch_file_format(self) -> None:
        assert isinstance(RootFormat(), BatchFileFormat)


class TestRootFormatRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_decode_tree(self) -> None:
        payload = _make_root_payload()
        fmt = RootFormat()
        records = await FormatRoundTrip.decode(fmt, payload)
        assert len(records) >= 1
        first = records[0]
        assert "tree_name" in first
        assert "n_entries" in first
        assert "branches" in first
        assert "data" in first
        assert isinstance(first["branches"], list)
        assert isinstance(first["data"], dict)

    async def test_decode_entries_count(self) -> None:
        payload = _make_root_payload()
        fmt = RootFormat()
        records = await FormatRoundTrip.decode(fmt, payload)
        assert len(records) >= 1
        assert records[0]["n_entries"] == 3

    async def test_decode_branch_data_bytes(self) -> None:

        payload = _make_root_payload()
        fmt = RootFormat()
        records = await FormatRoundTrip.decode(fmt, payload)
        assert len(records) >= 1
        data = records[0]["data"]
        assert "x" in data or "y" in data
        # Verify bytes can be reconstructed
        for branch_bytes in data.values():
            assert isinstance(branch_bytes, bytes)

    async def test_encode_raises_not_implemented(self) -> None:
        fmt = RootFormat()
        with self.assertRaisesRegex(NotImplementedError, "RootFormat"):
            await FormatRoundTrip.encode(
                fmt, [{"tree_name": "t", "n_entries": 0, "branches": [], "data": {}}]
            )


class TestRootFormatErrors(unittest.IsolatedAsyncioTestCase):
    async def test_decode_invalid_bytes_raises(self) -> None:
        fmt = RootFormat()

        async def _bad_iter():
            yield b"not a root file at all"

        with self.assertRaises(OSError):
            record_iter = await fmt.read(_bad_iter())
            async for _ in record_iter:
                pass


class TestRootFormatMissingDep(unittest.IsolatedAsyncioTestCase):
    async def test_import_error_message(self) -> None:
        import unittest.mock

        with unittest.mock.patch.dict("sys.modules", {"uproot": None}):
            with self.assertRaisesRegex(ImportError, 'pip install "pirn-core\\[root\\]"'):
                await RootFormat()._decode_full(b"")


class TestRootFormatNoDataLoss(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _write(populate) -> bytes:
        import tempfile
        from pathlib import Path

        import uproot

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "f.root"
            with uproot.recreate(path) as f:
                populate(f)
            return path.read_bytes()

    async def test_variable_length_branch_raises(self) -> None:
        import awkward as ak

        def populate(f) -> None:
            f.mktree("t", {"j": "var * float64"})
            f["t"].extend({"j": ak.Array([[1.0], [2.0, 3.0]])})

        with self.assertRaisesRegex(DataLossError, "branch 'j'"):
            await FormatRoundTrip.decode(RootFormat(), self._write(populate))

    async def test_non_tree_objects_are_named_and_directories_are_not_trees(self) -> None:
        import numpy as np

        def populate(f) -> None:
            f["h"] = np.histogram(np.arange(10))
            f["d/nested"] = {"y": np.arange(2)}

        (record,) = await FormatRoundTrip.decode(RootFormat(), self._write(populate))

        assert record["tree_name"] == "d/nested"
        assert record["skipped_objects"] == ["h (TH1D)"]

    async def test_file_with_only_histograms_raises(self) -> None:
        import numpy as np

        def populate(f) -> None:
            f["h"] = np.histogram(np.arange(10))

        with self.assertRaisesRegex(DataLossError, "TH1D"):
            await FormatRoundTrip.decode(RootFormat(), self._write(populate))

    async def test_dtypes_and_shapes_rebuild_the_arrays(self) -> None:
        import numpy as np

        def populate(f) -> None:
            f.mktree("t", {"v": ("float32", (2,))})
            f["t"].extend({"v": np.arange(6, dtype=np.float32).reshape(3, 2)})

        (record,) = await FormatRoundTrip.decode(RootFormat(), self._write(populate))

        rebuilt = np.frombuffer(record["data"]["v"], dtype=record["dtypes"]["v"])
        assert rebuilt.reshape(record["shapes"]["v"]).tolist() == [[0, 1], [2, 3], [4, 5]]
