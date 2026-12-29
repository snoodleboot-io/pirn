"""``MzmlFormat`` — mzML mass spectrometry batch encoder/decoder.

mzML is an XML-based open standard for mass spectrometry data used in
proteomics and metabolomics. ``pyteomics`` provides an efficient mzML
reader; ``lxml`` is used for writing.

Records are emitted as ONE record per spectrum::

    {
        "scan_number":       int,
        "ms_level":          int,
        "retention_time":    float,   # seconds
        "mz_array":          bytes,   # raw float64 little-endian bytes
        "intensity_array":   bytes,   # raw float64 little-endian bytes
        "id":                str,     # native spectrum id
        "extra_arrays":      dict,    # name -> {"dtype": str, "data": bytes}
        "precursors":        list,    # precursorList entries
        "scans":             list,    # scanList entries
        "params":            dict,    # every other spectrum-level term
        "skipped_chromatograms": list[str],  # chromatogram ids, not decoded
    }

A term that carries a unit and is not the retention time appears as
``{"value": ..., "unit": str}``. Chromatograms are not spectra, so their ids are
listed in ``skipped_chromatograms``; a file with chromatograms and no spectrum
raises :exc:`~pirn.exceptions.data_loss_error.DataLossError`, as does a retention
time in an unknown unit. File-level metadata (instrument, sample, software) is
not part of a spectrum record.

Encoding writes the peak and extra arrays, id, MS level and retention time. A
record with precursors, further scan terms or params raises
:exc:`~pirn.exceptions.data_loss_error.DataLossError`.

Install: ``pip install "pirn-core[pyteomics]"``.
"""

from __future__ import annotations

import base64
import io
from collections.abc import Iterable, Mapping
from types import ModuleType
from typing import TYPE_CHECKING, Any

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.data_loss_error import DataLossError

if TYPE_CHECKING:
    pass


class MzmlFormat(BatchFileFormat):
    """Whole-file mzML encoder/decoder backed by ``pyteomics``."""

    @property
    def name(self) -> str:
        return "mzml"

    async def _decode_full(self, payload: bytes) -> Iterable[Mapping[str, Any]]:
        pyteomics_mzml = OptionalDependency.require("pyteomics.mzml", extra="pyteomics")
        records: list[Mapping[str, Any]] = []
        with pyteomics_mzml.MzML(io.BytesIO(payload)) as reader:
            for spectrum in reader:
                records.append(self._spectrum_to_record(spectrum))
            # Same reader: constructing another one reloads the PSI-MS vocabulary.
            reader.reset()
            skipped = [str(c["id"]) for c in reader.iterfind("chromatogram")]
        if skipped and not records:
            raise DataLossError(
                f"MzmlFormat: file holds only chromatograms, which are not supported: {skipped}"
            )
        return [{**record, "skipped_chromatograms": skipped} for record in records]

    async def _encode_full(self, records: Iterable[Mapping[str, Any]]) -> bytes:
        lxml_etree = OptionalDependency.require("lxml.etree", extra="html")
        materialised = list(records)
        nsmap = {None: "http://psi.hupo.org/ms/mzml"}
        root = lxml_etree.Element("mzML", nsmap=nsmap)
        run_el = lxml_etree.SubElement(root, "run")
        spec_list = lxml_etree.SubElement(run_el, "spectrumList", count=str(len(materialised)))
        for index, record in enumerate(materialised):
            self._record_to_spectrum_element(spec_list, record, index, lxml_etree)
        buf = io.BytesIO()
        tree = lxml_etree.ElementTree(root)
        tree.write(
            buf,
            xml_declaration=True,
            encoding="utf-8",
            pretty_print=True,
        )
        return buf.getvalue()

    @staticmethod
    def _spectrum_to_record(spectrum: Any) -> dict[str, Any]:
        import numpy as np

        scan_number = 0
        scan_info = spectrum.get("scanList", {}).get("scan", [{}])
        if scan_info:
            scan_number = int(scan_info[0].get("scan start time", 0) * 1000)
        # pyteomics uses 'id' field for the spectrum identifier
        spec_id = spectrum.get("id", "")
        if "scan=" in str(spec_id):
            try:
                scan_number = int(str(spec_id).split("scan=")[-1])
            except ValueError:
                pass

        ms_level = int(spectrum.get("ms level", 1))
        retention_time = (
            MzmlFormat._seconds(scan_info[0].get("scan start time", 0.0)) if scan_info else 0.0
        )

        mz = spectrum.get("m/z array")
        intensity = spectrum.get("intensity array")
        mz_bytes = np.asarray(mz, dtype=np.float64).tobytes() if mz is not None else b""
        intensity_bytes = (
            np.asarray(intensity, dtype=np.float64).tobytes() if intensity is not None else b""
        )

        extra_arrays: dict[str, dict[str, Any]] = {}
        params: dict[str, Any] = {}
        # Held in their own record fields, or bookkeeping derived from them.
        consumed = (
            "index",
            "id",
            "defaultArrayLength",
            "count",
            "ms level",
            "m/z array",
            "intensity array",
            "precursorList",
            "scanList",
        )
        for key, value in spectrum.items():
            if key in consumed:
                continue
            if isinstance(value, np.ndarray):
                extra_arrays[str(key)] = MzmlFormat._array_entry(str(key), value)
            else:
                params[str(key)] = MzmlFormat._plain(value)

        scans = [MzmlFormat._plain(scan) for scan in spectrum.get("scanList", {}).get("scan", [])]
        if scans and "scan start time" in scans[0]:
            scans[0]["scan start time"] = retention_time
        precursors = spectrum.get("precursorList", {}).get("precursor", [])
        return {
            "scan_number": scan_number,
            "ms_level": ms_level,
            "retention_time": retention_time,
            "mz_array": mz_bytes,
            "intensity_array": intensity_bytes,
            "id": str(spec_id),
            "extra_arrays": extra_arrays,
            "precursors": [MzmlFormat._plain(precursor) for precursor in precursors],
            "scans": scans,
            "params": params,
        }

    @staticmethod
    def _seconds(value: Any) -> float:
        unit = getattr(value, "unit_info", None)
        if unit in (None, "second"):
            return float(value)
        if unit == "minute":
            return float(value) * 60.0
        raise DataLossError(f"MzmlFormat: unsupported retention time unit {unit!r}")

    @staticmethod
    def _array_entry(name: str, array: Any) -> dict[str, Any]:
        if array.dtype.hasobject:
            raise DataLossError(f"MzmlFormat: array {name!r} has no byte representation")
        return {"dtype": array.dtype.str, "data": array.tobytes()}

    @staticmethod
    def _plain(value: Any) -> Any:
        """Convert pyteomics' dict/unit subclasses to builtins, keeping units."""
        # Read through a second name, which isinstance() does not narrow to Unknown.
        untyped: Any = value
        if isinstance(value, Mapping):
            mapping: Mapping[Any, Any] = untyped
            return {str(k): MzmlFormat._plain(v) for k, v in mapping.items()}
        if isinstance(value, list):
            items: list[Any] = untyped
            return [MzmlFormat._plain(item) for item in items]
        unit = getattr(value, "unit_info", None)
        plain: Any = value
        for builtin in (str, int, float):
            if isinstance(value, builtin):
                plain = builtin(value)
                break
        return plain if unit is None else {"value": plain, "unit": str(unit)}

    @staticmethod
    def _record_to_spectrum_element(
        parent: Any,
        record: Mapping[str, Any],
        index: int,
        etree: ModuleType,
    ) -> None:
        import numpy as np

        scan_number = record.get("scan_number", index + 1)
        ms_level = record.get("ms_level", 1)
        retention_time = record.get("retention_time", 0.0)
        mz_raw = record.get("mz_array", b"")
        intensity_raw = record.get("intensity_array", b"")
        if not isinstance(mz_raw, (bytes, bytearray)):
            raise TypeError(f"MzmlFormat: 'mz_array' must be bytes, got {type(mz_raw).__name__}")
        if not isinstance(intensity_raw, (bytes, bytearray)):
            raise TypeError(
                f"MzmlFormat: 'intensity_array' must be bytes, got {type(intensity_raw).__name__}"
            )
        scans = record.get("scans", [])
        if (
            record.get("precursors")
            or record.get("params")
            or len(scans) > 1
            or any(set(scan) - {"scan start time"} for scan in scans)
        ):
            raise DataLossError(
                f"MzmlFormat: record {index} has precursors, params or scan terms "
                "that this encoder cannot write"
            )
        mz_arr = np.frombuffer(mz_raw, dtype=np.float64)
        intensity_arr = np.frombuffer(intensity_raw, dtype=np.float64)
        arrays: list[tuple[str, Any]] = [
            ("m/z array", mz_arr),
            ("intensity array", intensity_arr),
        ]
        for array_name, entry in dict(record.get("extra_arrays", {})).items():
            arrays.append((array_name, np.frombuffer(entry["data"], dtype=entry["dtype"])))

        spec_el = etree.SubElement(
            parent,
            "spectrum",
            index=str(index),
            id=str(record.get("id") or f"scan={scan_number}"),
            defaultArrayLength=str(len(mz_arr)),
        )
        # cvParam elements for ms level and retention time
        etree.SubElement(
            spec_el,
            "cvParam",
            accession="MS:1000511",
            name="ms level",
            value=str(ms_level),
        )
        scan_list = etree.SubElement(spec_el, "scanList", count="1")
        scan_el = etree.SubElement(scan_list, "scan")
        etree.SubElement(
            scan_el,
            "cvParam",
            accession="MS:1000016",
            name="scan start time",
            value=str(retention_time),
            unitName="second",
        )
        binary_array_list = etree.SubElement(spec_el, "binaryDataArrayList", count=str(len(arrays)))

        type_names = {
            "f4": "32-bit float",
            "f8": "64-bit float",
            "i4": "32-bit integer",
            "i8": "64-bit integer",
        }
        for array_name, array in arrays:
            type_code = f"{array.dtype.kind}{array.dtype.itemsize}"
            if type_code not in type_names:
                raise DataLossError(
                    f"MzmlFormat: array {array_name!r} has unsupported dtype {array.dtype}"
                )
            bda = etree.SubElement(binary_array_list, "binaryDataArray")
            etree.SubElement(bda, "cvParam", accession="MS:1000786", name=array_name)
            etree.SubElement(bda, "cvParam", accession="MS:1000576", name="no compression")
            etree.SubElement(bda, "cvParam", accession="MS:1000523", name=type_names[type_code])
            binary_el = etree.SubElement(bda, "binary")
            little_endian = array.astype(array.dtype.newbyteorder("<"))
            binary_el.text = base64.b64encode(little_endian.tobytes()).decode("ascii")
