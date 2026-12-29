"""Tests for :class:`DlisFormat`."""

from __future__ import annotations

import importlib.util
import sys
import unittest
import unittest.mock

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.connectors.file_formats.dlis_format import DlisFormat
from pirn.exceptions.data_loss_error import DataLossError
from tests.unit.domains.connectors.file_formats._dlis_writer import DlisWriter
from tests.unit.domains.connectors.file_formats._format_round_trip import (
    FormatRoundTrip,
)


class TestDlisFormatConstruction(unittest.TestCase):
    def test_name(self) -> None:
        assert DlisFormat().name == "dlis"

    def test_streaming_false(self) -> None:
        assert DlisFormat().streaming is False

    def test_inherits_batch_base(self) -> None:
        assert isinstance(DlisFormat(), BatchFileFormat)


def _two_row_writer(*, encrypt_second_row: bool = False) -> DlisWriter:
    writer = DlisWriter().file_header()
    writer.channels([("DEPT", 2, "m"), ("GR", 2, "gAPI")]).frame("MAIN", ["DEPT", "GR"])
    writer.frame_data("MAIN", 1, DlisWriter.floats(1.0, 2.0))
    return writer.frame_data("MAIN", 2, DlisWriter.floats(3.0, 4.0), encrypted=encrypt_second_row)


class TestDlisFormatDecode(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        if importlib.util.find_spec("dlisio") is None:
            self.skipTest("dlisio not installed")

    async def test_decodes_channels_with_dtype_shape_and_units(self) -> None:
        import numpy as np

        records = await FormatRoundTrip.decode(DlisFormat(), _two_row_writer().render())

        assert [r["channel_name"] for r in records] == ["DEPT", "GR"]
        gr = records[1]
        assert np.frombuffer(gr["data"], dtype=gr["dtype"]).tolist() == [2.0, 4.0]
        assert (gr["shape"], gr["units"], gr["logical_file"]) == ([2], "gAPI", 0)

    async def test_encrypted_record_raises(self) -> None:
        payload = _two_row_writer(encrypt_second_row=True).render()
        with self.assertRaisesRegex(DataLossError, "encrypted"):
            await FormatRoundTrip.decode(DlisFormat(), payload)

    async def test_truncated_file_raises(self) -> None:
        with self.assertRaisesRegex(DataLossError, "cannot be read completely"):
            await FormatRoundTrip.decode(DlisFormat(), _two_row_writer().render()[:-7])

    async def test_no_format_data_is_named_as_skipped(self) -> None:
        payload = _two_row_writer().no_format("BLOB", b"opaque").render()
        records = await FormatRoundTrip.decode(DlisFormat(), payload)
        assert "NO-FORMAT:BLOB" in records[0]["skipped_objects"]

    async def test_file_without_frames_raises(self) -> None:
        payload = DlisWriter().file_header().no_format("BLOB", b"opaque").render()
        with self.assertRaisesRegex(DataLossError, "no frame curve data"):
            await FormatRoundTrip.decode(DlisFormat(), payload)

    async def test_every_logical_file_is_identified(self) -> None:
        writer = _two_row_writer()
        writer.file_header().channels([("X", 2, "")]).frame("MAIN", ["X"])
        writer.frame_data("MAIN", 1, DlisWriter.floats(9.0))

        records = await FormatRoundTrip.decode(DlisFormat(), writer.render())

        assert [(r["logical_file"], r["channel_name"]) for r in records] == [
            (0, "DEPT"),
            (0, "GR"),
            (1, "X"),
        ]


class TestDlisFormatErrors(unittest.IsolatedAsyncioTestCase):
    async def test_encode_raises_not_implemented(self) -> None:
        fmt = DlisFormat()
        with self.assertRaisesRegex(NotImplementedError, "write is not supported"):
            await fmt._encode_full([])


class TestDlisFormatMissingDep(unittest.IsolatedAsyncioTestCase):
    async def test_import_error_message(self) -> None:
        with unittest.mock.patch.dict(sys.modules, {"dlisio": None}):
            fmt = DlisFormat()
            with self.assertRaisesRegex(ImportError, "pirn-core\\[dlis\\]"):
                await fmt._decode_full(b"")
