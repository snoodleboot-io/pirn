"""Tests for :class:`NiftiFormat` — NIfTI neuroimaging format."""

from __future__ import annotations

import importlib.util
import unittest
from unittest.mock import patch

if importlib.util.find_spec("nibabel") is None:
    raise unittest.SkipTest("nibabel not installed")

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.connectors.file_formats.nifti_format import NiftiFormat
from pirn.exceptions.backend_capability_error import BackendCapabilityError
from pirn.exceptions.data_loss_error import DataLossError
from tests.unit.domains.connectors.file_formats._format_round_trip import (
    FormatRoundTrip,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_nifti_bytes() -> bytes:
    """Return a minimal valid NIfTI file as bytes."""
    import tempfile
    from pathlib import Path

    import nibabel as nib
    import numpy as np

    data = np.zeros((4, 4, 4), dtype=np.float32)
    data[1, 1, 1] = 1.0

    affine = np.eye(4)
    img = nib.Nifti1Image(data, affine)
    with tempfile.TemporaryDirectory() as tmpdir:
        path = Path(tmpdir) / "image.nii"
        nib.save(img, str(path))
        return path.read_bytes()


async def _decode_bytes(fmt: NiftiFormat, payload: bytes) -> list[dict]:
    async def _iter():
        yield payload

    records = []
    async for rec in await fmt.read(_iter()):
        records.append(dict(rec))
    return records


# ---------------------------------------------------------------------------
# Construction
# ---------------------------------------------------------------------------


class TestNiftiFormatConstruction(unittest.TestCase):
    def test_is_batch_format(self) -> None:
        assert isinstance(NiftiFormat(), BatchFileFormat)

    def test_streaming_false(self) -> None:
        assert NiftiFormat().streaming is False

    def test_name(self) -> None:
        assert NiftiFormat().name == "nifti"


# ---------------------------------------------------------------------------
# Round-trip
# ---------------------------------------------------------------------------


class TestNiftiFormatRoundTrip(unittest.IsolatedAsyncioTestCase):
    async def test_decode_record_shape(self) -> None:
        payload = _make_nifti_bytes()
        records = await _decode_bytes(NiftiFormat(), payload)
        assert len(records) == 1
        record = records[0]
        assert "shape" in record
        assert "dtype" in record
        assert "affine" in record
        assert "header" in record
        assert "data" in record

    async def test_round_trip_preserves_shape_and_data(self) -> None:
        import numpy as np

        payload = _make_nifti_bytes()
        fmt = NiftiFormat()
        records = await _decode_bytes(fmt, payload)
        assert records[0]["shape"] == (4, 4, 4)
        # Re-encode and decode again
        encoded = await FormatRoundTrip.encode(fmt, records)
        decoded = await FormatRoundTrip.decode(fmt, encoded)
        assert decoded[0]["shape"] == (4, 4, 4)
        original_arr = np.frombuffer(records[0]["data"], dtype=records[0]["dtype"])
        recovered_arr = np.frombuffer(decoded[0]["data"], dtype=decoded[0]["dtype"])
        assert np.allclose(original_arr, recovered_arr)

    async def test_decode_affine_is_list_of_lists(self) -> None:
        payload = _make_nifti_bytes()
        records = await _decode_bytes(NiftiFormat(), payload)
        affine = records[0]["affine"]
        assert isinstance(affine, list)
        assert isinstance(affine[0], list)

    async def test_decode_data_is_bytes(self) -> None:
        payload = _make_nifti_bytes()
        records = await _decode_bytes(NiftiFormat(), payload)
        assert isinstance(records[0]["data"], bytes)


# ---------------------------------------------------------------------------
# Error paths
# ---------------------------------------------------------------------------


class TestNiftiFormatErrors(unittest.IsolatedAsyncioTestCase):
    async def test_encode_empty_raises(self) -> None:
        fmt = NiftiFormat()

        async def _empty():
            return
            yield

        with self.assertRaisesRegex(ValueError, "empty"):
            async for _ in await fmt.write(_empty()):
                pass

    async def test_encode_invalid_data_type_raises(self) -> None:
        fmt = NiftiFormat()

        async def _records():
            yield {
                "shape": (1, 1, 1),
                "dtype": "float32",
                "affine": [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0], [0, 0, 0, 1]],
                "header": {},
                "data": "not bytes",
            }

        with self.assertRaises(TypeError):
            async for _ in await fmt.write(_records()):
                pass


# ---------------------------------------------------------------------------
# Missing dependency guard
# ---------------------------------------------------------------------------


class TestNiftiFormatMissingDep(unittest.IsolatedAsyncioTestCase):
    async def test_decode_raises_on_missing_nibabel(self) -> None:
        with patch.dict("sys.modules", {"nibabel": None}):
            with self.assertRaisesRegex(ImportError, 'pip install "pirn-health\\[health\\]"'):
                await NiftiFormat()._decode_full(b"not-nifti")


class TestNiftiFormatNoDataLoss(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def _save(image) -> bytes:
        import tempfile
        from pathlib import Path

        import nibabel as nib

        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "image.nii"
            nib.save(image, str(path))
            return path.read_bytes()

    async def test_64_bit_integers_keep_every_bit(self) -> None:
        import nibabel as nib
        import numpy as np

        data = np.array([2**53 + 1, 5], dtype=np.int64).reshape(2, 1, 1)
        payload = self._save(nib.Nifti1Image(data, np.eye(4), dtype=np.int64))

        (record,) = await _decode_bytes(NiftiFormat(), payload)

        assert np.frombuffer(record["data"], dtype=record["dtype"]).tolist() == [2**53 + 1, 5]

    async def test_extensions_and_header_survive_a_round_trip(self) -> None:
        import nibabel as nib
        import numpy as np

        image = nib.Nifti1Image(np.zeros((2, 2, 2), np.int16), np.eye(4))
        image.header["descrip"] = b"session 7"
        image.header.extensions.append(nib.nifti1.Nifti1Extension("comment", b"sidecar"))
        fmt = NiftiFormat()

        records = await _decode_bytes(fmt, self._save(image))
        (again,) = await _decode_bytes(fmt, await FormatRoundTrip.encode(fmt, records))

        for record in (records[0], again):
            assert [e["code"] for e in record["extensions"]] == [6]
            assert record["extensions"][0]["content"].rstrip(b"\x00") == b"sidecar"
            assert record["header"]["descrip"] == b"session 7"

    async def test_nibabel_without_extension_bytes_raises_capability_error(self) -> None:
        import nibabel as nib
        import numpy as np

        class _OldExtension:
            """The nibabel 5.2 extension surface: no ``content``."""

            def get_code(self) -> int:
                return 6

        image = nib.Nifti1Image(np.zeros((2, 2, 2), np.int16), np.eye(4))
        payload = self._save(image)
        loaded = nib.Nifti1Image.from_bytes(payload)
        loaded.header.extensions = [_OldExtension()]
        with patch("nibabel.load", return_value=loaded):
            with self.assertRaisesRegex(BackendCapabilityError, "nibabel>=5.3"):
                await _decode_bytes(NiftiFormat(), payload)

    async def test_structured_voxels_raise(self) -> None:
        import nibabel as nib
        import numpy as np

        rgb = np.zeros((2, 2, 2), dtype=[("R", "u1"), ("G", "u1"), ("B", "u1")])
        with self.assertRaisesRegex(DataLossError, "structured"):
            await _decode_bytes(NiftiFormat(), self._save(nib.Nifti1Image(rgb, np.eye(4))))

    async def test_encoding_a_second_record_raises(self) -> None:
        records = await _decode_bytes(NiftiFormat(), _make_nifti_bytes())
        with self.assertRaisesRegex(DataLossError, "holds one image"):
            await FormatRoundTrip.encode(NiftiFormat(), records * 2)
