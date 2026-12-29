"""Round-trip and validation tests for :class:`GribFormat`."""

from __future__ import annotations

import importlib.util
import unittest

import pytest

if importlib.util.find_spec("cfgrib") is None:
    raise unittest.SkipTest("cfgrib not installed")
if importlib.util.find_spec("eccodes") is None:
    raise unittest.SkipTest("eccodes not installed")

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.connectors.file_formats.grib_format import GribFormat
from pirn.exceptions.data_loss_error import DataLossError
from tests.unit.domains.connectors.file_formats._format_round_trip import (
    FormatRoundTrip,
)


def _make_grib_payload() -> bytes:
    """Return a minimal GRIB2 file as bytes using eccodes."""
    import io

    import eccodes

    buf = io.BytesIO()
    # Create a minimal GRIB2 sample (surface temperature)
    sample_id = eccodes.codes_grib_new_from_samples("regular_ll_pl_grib2")
    try:
        eccodes.codes_set(sample_id, "shortName", "t")
        eccodes.codes_set(sample_id, "typeOfLevel", "isobaricInhPa")
        eccodes.codes_set(sample_id, "level", 500)
        eccodes.codes_write(sample_id, buf)
    finally:
        eccodes.codes_release(sample_id)
    return buf.getvalue()


class TestGribFormatConstruction(unittest.TestCase):
    def test_name(self) -> None:
        assert GribFormat().name == "grib"

    def test_streaming_false(self) -> None:
        assert GribFormat().streaming is False

    def test_inherits_batch_file_format(self) -> None:
        assert isinstance(GribFormat(), BatchFileFormat)


class TestGribFormatRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_encode_raises_not_implemented(self) -> None:
        fmt = GribFormat()
        with self.assertRaisesRegex(NotImplementedError, "GribFormat"):
            await FormatRoundTrip.encode(
                fmt,
                [
                    {
                        "shortName": "t",
                        "name": "Temperature",
                        "typeOfLevel": "isobaricInhPa",
                        "level": 500,
                        "stepRange": "0",
                        "values": b"",
                    }
                ],
            )

    async def test_decode_structure(self) -> None:
        if importlib.util.find_spec("eccodes") is None:
            self.skipTest("eccodes not installed")
        try:
            payload = _make_grib_payload()
        except Exception:
            pytest.skip("eccodes sample files not available in this environment")
        fmt = GribFormat()
        records = await FormatRoundTrip.decode(fmt, payload)
        assert len(records) >= 1
        first = records[0]
        assert "shortName" in first
        assert "name" in first
        assert "typeOfLevel" in first
        assert "level" in first
        assert "stepRange" in first
        assert "values" in first
        assert isinstance(first["values"], bytes)


class TestGribFormatErrors(unittest.IsolatedAsyncioTestCase):
    async def test_decode_empty_bytes_yields_no_records(self) -> None:
        fmt = GribFormat()

        async def _empty_iter():
            yield b""

        record_iter = await fmt.read(_empty_iter())
        records = [r async for r in record_iter]
        assert records == []


class TestGribFormatMissingDep(unittest.IsolatedAsyncioTestCase):
    async def test_import_error_message(self) -> None:
        import unittest.mock

        with unittest.mock.patch.dict("sys.modules", {"cfgrib": None, "eccodes": None}):
            with self.assertRaisesRegex(ImportError, "pirn-core\\[grib\\]"):
                await GribFormat()._decode_full(b"")


class TestGribFormatNoDataLoss(unittest.IsolatedAsyncioTestCase):
    async def test_every_field_of_a_multi_field_message_is_decoded(self) -> None:
        import tempfile

        import eccodes

        multi = eccodes.codes_grib_multi_new()
        for short_name in ("u", "v"):
            handle = eccodes.codes_grib_new_from_samples("regular_ll_pl_grib2")
            eccodes.codes_set(handle, "shortName", short_name)
            eccodes.codes_grib_multi_append(handle, 4, multi)
            eccodes.codes_release(handle)
        with tempfile.TemporaryFile() as fh:
            eccodes.codes_grib_multi_write(multi, fh)
            eccodes.codes_grib_multi_release(multi)
            fh.seek(0)
            payload = fh.read()
        eccodes.codes_grib_multi_support_off()

        records = await FormatRoundTrip.decode(GribFormat(), payload)

        assert [record["shortName"] for record in records] == ["u", "v"]

    async def test_message_with_damaged_indicator_raises(self) -> None:
        good = _make_grib_payload()
        with self.assertRaisesRegex(DataLossError, "not part of any readable GRIB message"):
            await FormatRoundTrip.decode(GribFormat(), good + b"XXXX" + good[4:] + good)

    async def test_truncated_message_raises(self) -> None:
        good = _make_grib_payload()
        with self.assertRaisesRegex(DataLossError, "corrupt or truncated"):
            await FormatRoundTrip.decode(GribFormat(), good + good[:-30])

    async def test_payload_without_messages_raises(self) -> None:
        with self.assertRaisesRegex(DataLossError, "no GRIB message"):
            await FormatRoundTrip.decode(GribFormat(), b"not a grib file")

    async def test_gts_bulletin_wrapping_is_reported_not_rejected(self) -> None:
        good = _make_grib_payload()
        # The sequence number 7777 must not read as a GRIB end section.
        header = b"\x01\r\r\n7777\r\r\nHHXA50 ECMF 281200\r\r\n"
        trailer = b"\r\r\n\x03"

        records = await FormatRoundTrip.decode(GribFormat(), header + good + trailer)

        assert [record["shortName"] for record in records] == ["t"]
        assert records[0]["skipped_bytes"] == [
            {"offset": 0, "length": len(header), "format": "unknown"},
            {"offset": len(header) + len(good), "length": len(trailer), "format": "unknown"},
        ]

    async def test_bufr_messages_are_reported_not_rejected(self) -> None:
        import eccodes

        handle = eccodes.codes_bufr_new_from_samples("BUFR4")
        bufr = eccodes.codes_get_message(handle)
        eccodes.codes_release(handle)
        good = _make_grib_payload()

        records = await FormatRoundTrip.decode(GribFormat(), good + bufr + good)

        assert len(records) == 2
        assert records[0]["skipped_bytes"] == [
            {"offset": len(good), "length": len(bufr), "format": "BUFR"}
        ]

    async def test_payload_holding_only_bufr_raises(self) -> None:
        import eccodes

        handle = eccodes.codes_bufr_new_from_samples("BUFR4")
        bufr = eccodes.codes_get_message(handle)
        eccodes.codes_release(handle)

        with self.assertRaisesRegex(DataLossError, "no GRIB message"):
            await FormatRoundTrip.decode(GribFormat(), bufr)

    async def test_zero_padding_between_messages_is_accepted(self) -> None:
        good = _make_grib_payload()
        records = await FormatRoundTrip.decode(GribFormat(), good + bytes(16) + good + bytes(3))
        assert len(records) == 2
        assert records[0]["skipped_bytes"] == []

    async def test_missing_points_are_nan_and_grid_is_reported(self) -> None:
        import io

        import eccodes
        import numpy as np

        handle = eccodes.codes_grib_new_from_samples("regular_ll_pl_grib2")
        values = eccodes.codes_get_values(handle)
        eccodes.codes_set(handle, "bitmapPresent", 1)
        values[:3] = 9999
        eccodes.codes_set_values(handle, values)
        buf = io.BytesIO()
        eccodes.codes_write(handle, buf)
        eccodes.codes_release(handle)

        (record,) = await FormatRoundTrip.decode(GribFormat(), buf.getvalue())

        decoded = np.frombuffer(record["values"], dtype=np.float64)
        assert np.isnan(decoded[:3]).all()
        assert not np.isnan(decoded[3:]).any()
        assert record["header"]["Ni"] * record["header"]["Nj"] == decoded.size
        assert "dataDate" in record["header"]
