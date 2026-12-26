"""Round-trip and validation tests for :class:`ZarrFormat`."""

from __future__ import annotations

import importlib.util
import os
import tempfile
import unittest

import pytest

if importlib.util.find_spec("zarr") is None:
    raise unittest.SkipTest("zarr not installed")
if importlib.util.find_spec("numpy") is None:
    raise unittest.SkipTest("numpy not installed")

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.connectors.file_formats.zarr_format import (
    ZarrFormat,
)
from tests.unit.domains.connectors.file_formats._format_round_trip import (
    FormatRoundTrip,
)

# Zarr v3 emits warnings about structured-dtype spec stability that are
# not relevant to round-trip semantics in pirn's usage. Apply via the
# ``filterwarnings`` mark so it sticks for every test in this module.
pytestmark = pytest.mark.filterwarnings(
    "ignore:.*does not have a Zarr V3 specification.*",
)


class TestZarrFormatConstruction(unittest.TestCase):
    def test_default_arguments(self) -> None:
        fmt = ZarrFormat()
        assert fmt.dataset_path == "data"
        assert fmt.chunks is None
        assert fmt.field_names is None

    def test_custom_dataset_path(self) -> None:
        fmt = ZarrFormat(dataset_path="rows")
        assert fmt.dataset_path == "rows"

    def test_empty_dataset_path_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ZarrFormat(dataset_path="")

    def test_non_string_dataset_path_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ZarrFormat(dataset_path=42)  # pyright: ignore[reportArgumentType]  # wrong type on purpose: constructor must reject it

    def test_invalid_chunks_type(self) -> None:
        with self.assertRaises(TypeError):
            ZarrFormat(chunks=[10])  # pyright: ignore[reportArgumentType]  # wrong type on purpose: constructor must reject it

    def test_negative_chunk_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ZarrFormat(chunks=(0,))

    def test_non_int_chunk_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ZarrFormat(chunks=(1.5,))  # pyright: ignore[reportArgumentType]  # wrong type on purpose: constructor must reject it

    def test_invalid_field_names_type(self) -> None:
        with self.assertRaises(TypeError):
            ZarrFormat(field_names="ab")

    def test_empty_field_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            ZarrFormat(field_names=("a", ""))


class TestZarrFormatBasics(unittest.TestCase):
    def test_name(self) -> None:
        assert ZarrFormat().name == "zarr"

    def test_streaming_property(self) -> None:
        assert ZarrFormat().streaming is False

    def test_inherits_batch_base(self) -> None:
        assert isinstance(ZarrFormat(), BatchFileFormat)


class TestZarrFormatRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_round_trip_basic(self) -> None:
        records = [
            {"id": 1, "name": "alpha", "score": 1.5, "active": True},
            {"id": 2, "name": "beta", "score": 2.25, "active": False},
            {"id": 3, "name": "gamma", "score": 3.75, "active": True},
        ]
        fmt = ZarrFormat()
        await FormatRoundTrip.assert_round_trip(fmt, records)

    async def test_round_trip_single_row(self) -> None:
        records = [{"id": 42, "name": "solo", "score": 9.0}]
        fmt = ZarrFormat()
        await FormatRoundTrip.assert_round_trip(fmt, records)

    async def test_round_trip_custom_dataset_path(self) -> None:
        records = [{"id": 1, "label": "alpha"}]
        fmt = ZarrFormat(dataset_path="custom")
        await FormatRoundTrip.assert_round_trip(fmt, records)

    async def test_round_trip_with_chunks(self) -> None:
        records = [{"id": i, "value": float(i) * 0.5} for i in range(8)]
        fmt = ZarrFormat(chunks=(4,))
        await FormatRoundTrip.assert_round_trip(fmt, records)

    async def test_empty_payload_rejected(self) -> None:
        fmt = ZarrFormat()
        with self.assertRaises(ValueError):
            await FormatRoundTrip.encode(fmt, [])

    async def test_decode_unknown_dataset_raises(self) -> None:
        records = [{"id": 1, "label": "x"}]
        writer = ZarrFormat(dataset_path="data")
        payload = await FormatRoundTrip.encode(writer, records)
        reader = ZarrFormat(dataset_path="missing")
        with self.assertRaises(ValueError):
            await FormatRoundTrip.decode(reader, payload)


class TestZarrFormatSecureTempFiles(unittest.IsolatedAsyncioTestCase):
    """The encode (library-write) and decode (payload-write) paths use
    ``tempfile.mkstemp`` (atomic create, 0600) and clean up after themselves —
    no ``.zarr.zip`` working files linger in the system temp dir (issue #87)."""

    @staticmethod
    def _temp_zarr_files() -> set[str]:
        tmp_dir = tempfile.gettempdir()
        return {name for name in os.listdir(tmp_dir) if name.endswith(".zarr.zip")}

    async def test_round_trip_leaves_no_temp_files(self) -> None:
        before = self._temp_zarr_files()
        records = [{"id": 1, "name": "alpha", "score": 1.5}]
        fmt = ZarrFormat()
        payload = await FormatRoundTrip.encode(fmt, records)  # library-write path
        await FormatRoundTrip.decode(fmt, payload)  # payload-write path
        assert self._temp_zarr_files() == before, "encode/decode leaked a temp file"

    async def test_decode_failure_leaves_no_temp_files(self) -> None:
        before = self._temp_zarr_files()
        fmt = ZarrFormat()
        # The exception TYPE is a zarr-version-dependent implementation detail:
        # some versions raise zipfile.BadZipFile from the stdlib zip open, others
        # raise AttributeError from zarr's own ZipStore when the open fails before
        # `_zf` is bound (seen in CI). The test's actual contract is that a failed
        # decode of invalid bytes raises *something* (never silently succeeds) and
        # leaks no temp files — narrowing the type breaks across zarr releases
        # (PIR-761).
        with self.assertRaises(Exception):  # noqa: B017 — raised type depends on the zarr major version
            await FormatRoundTrip.decode(fmt, b"not a valid zarr zip payload")
        assert self._temp_zarr_files() == before, "failed decode leaked a temp file"
