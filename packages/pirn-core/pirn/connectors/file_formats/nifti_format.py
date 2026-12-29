"""``NiftiFormat`` — NIfTI neuroimaging batch encoder/decoder.

NIfTI (Neuroimaging Informatics Technology Initiative) is the standard
container for MRI, fMRI, and related neuroimaging data. ``nibabel`` is
the reference Python binding; it expects a filesystem path so this
implementation uses a temporary file for I/O.

Records are emitted as ONE record per file with shape::

    {
        "shape":   tuple[int, ...],   # voxel dimensions
        "dtype":   str,               # numpy dtype name
        "affine":  list[list[float]], # 4x4 affine matrix
        "header":  dict,              # selected header fields
        "data":    bytes,             # image array bytes, C order
        "extensions": list[dict],     # {"code": int, "content": bytes}
    }

``data`` keeps the stored dtype; when the header scales the voxels
(``scl_slope``/``scl_inter``) it holds the scaled values in the floating dtype
``nibabel`` produces. Structured (RGB/RGBA) images raise
:exc:`~pirn.exceptions.data_loss_error.DataLossError`, as does encoding more
than one record into the single image a file holds. A file with header
extensions needs ``nibabel>=5.3`` and raises
:exc:`~pirn.exceptions.backend_capability_error.BackendCapabilityError` on older
releases.

Install: ``pip install "pirn-health[health]"``.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.backend_capability_error import BackendCapabilityError
from pirn.exceptions.data_loss_error import DataLossError

if TYPE_CHECKING:
    pass


class NiftiFormat(BatchFileFormat):
    """Whole-file NIfTI encoder/decoder backed by ``nibabel``."""

    @property
    def name(self) -> str:
        return "nifti"

    async def _decode_full(self, payload: bytes) -> Iterable[Mapping[str, Any]]:
        import numpy as np

        nib = OptionalDependency.require("nibabel", extra="health", package="pirn-health")
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "image.nii"
            path.write_bytes(payload)
            img = nib.load(str(path))
            # get_fdata() would force float64, rounding 64-bit integers.
            array = np.asanyarray(img.dataobj)
            if array.dtype.names:
                raise DataLossError(
                    f"NiftiFormat: structured voxel type {array.dtype} is not supported"
                )
            record: dict[str, Any] = {
                "shape": tuple(int(d) for d in img.shape),
                "dtype": str(array.dtype),
                "affine": img.affine.tolist(),
                "header": self._extract_header(img.header),
                "data": array.tobytes(),
                "extensions": [self._extension_entry(ext) for ext in img.header.extensions],
            }
        return [record]

    async def _encode_full(self, records: Iterable[Mapping[str, Any]]) -> bytes:
        import numpy as np

        nib = OptionalDependency.require("nibabel", extra="health", package="pirn-health")
        materialised = list(records)
        if not materialised:
            raise ValueError("NiftiFormat: cannot encode an empty record stream.")
        if len(materialised) > 1:
            raise DataLossError(
                f"NiftiFormat: a file holds one image, got {len(materialised)} records"
            )
        record = materialised[0]
        shape = tuple(record["shape"])
        dtype = np.dtype(record["dtype"])
        affine = np.array(record["affine"], dtype=np.float64)
        raw = record["data"]
        if not isinstance(raw, (bytes, bytearray)):
            raise TypeError(f"NiftiFormat: 'data' must be bytes, got {type(raw).__name__}")
        array = np.frombuffer(raw, dtype=dtype).reshape(shape)
        header = nib.Nifti1Header()
        # These describe the on-disk layout, which the array itself dictates.
        layout = ("sizeof_hdr", "dim", "datatype", "bitpix", "vox_offset", "magic")
        for key, value in dict(record.get("header", {})).items():
            if key not in (*layout, "scl_slope", "scl_inter"):
                header[key] = value
        for extension in record.get("extensions", []):
            header.extensions.append(
                nib.nifti1.Nifti1Extension(extension["code"], extension["content"])
            )
        img = nib.Nifti1Image(array, affine, header, dtype=dtype)
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / "image.nii"
            nib.save(img, str(path))
            return path.read_bytes()

    @staticmethod
    def _extension_entry(extension: Any) -> dict[str, Any]:
        # nibabel declares no floor in pirn-core, and only 5.3+ exposes the raw bytes.
        if not hasattr(extension, "content"):
            raise BackendCapabilityError(
                "NiftiFormat: reading NIfTI header extensions requires nibabel>=5.3"
            )
        return {"code": int(extension.get_code()), "content": bytes(extension.content)}

    @staticmethod
    def _extract_header(header: Any) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key in header.keys():
            value = header[key]
            result[key] = value.tolist() if hasattr(value, "tolist") else value
        return result
