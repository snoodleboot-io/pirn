"""``GribFormat`` — GRIB meteorological data batch decoder (read-only).

GRIB (GRIdded Binary) is the WMO standard format for numerical weather
prediction data. The reference Python binding is ``cfgrib``, which
wraps the ``eccodes`` C library.

Records are emitted as ONE record per GRIB field (a GRIB2 message that packs
several fields yields one record for each)::

    {
        "shortName":    str,
        "name":         str,
        "typeOfLevel":  str,
        "level":        int | float,
        "stepRange":    str,
        "values":       bytes,    # float64; points the bitmap marks missing are NaN
        "header":       dict,     # ls, geography, time and mars namespace keys
        "skipped_bytes": list[dict],  # {"offset": int, "length": int, "format": str}
    }

Operational WMO feeds wrap messages in GTS bulletin headers and mix in BUFR.
Those bytes are not GRIB data, so they are not decoded; every record carries the
same ``skipped_bytes`` list of the ranges outside the GRIB messages (zero
padding excepted), with ``format`` ``"BUFR"`` for a whole BUFR message and
``"unknown"`` otherwise.

Decoding never returns partial GRIB data. A corrupt or truncated message, a
damaged one the decoder stepped over (skipped bytes holding a ``GRIB``
indicator, or binary bytes holding a ``7777`` end section), a payload with no
GRIB message, or a field whose keys or values cannot be read raises
:exc:`~pirn.exceptions.data_loss_error.DataLossError`.

Encode is not supported because producing GRIB messages requires the
``eccodes`` library's write API, which is outside the scope of this
connector.

Install: ``pip install "pirn-core[grib]"``.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Iterable, Mapping
from typing import Any

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.data_loss_error import DataLossError


class GribFormat(BatchFileFormat):
    """Whole-file GRIB decoder backed by ``cfgrib``.

    Decode emits one record per GRIB field. Encode is not supported.
    """

    @property
    def name(self) -> str:
        return "grib"

    async def _decode_full(self, payload: bytes) -> Iterable[Mapping[str, Any]]:
        OptionalDependency.require("cfgrib", extra="grib")
        eccodes = OptionalDependency.require("eccodes", extra="grib")
        tmp_path = self._write_temp(payload, ".grib2")
        records: list[Mapping[str, Any]] = []
        spans: list[tuple[int, int]] = []
        try:
            # Off by default in eccodes, which then returns only the first field
            # of a multi-field GRIB2 message.
            eccodes.codes_grib_multi_support_on()
            with open(tmp_path, "rb") as fh:
                try:
                    while (msg := eccodes.codes_grib_new_from_file(fh)) is not None:
                        try:
                            offset = int(eccodes.codes_get(msg, "offset"))
                            spans.append(
                                (offset, self._message_length(payload, offset, msg, eccodes))
                            )
                            records.append(self._extract_message(msg, eccodes))
                        finally:
                            eccodes.codes_release(msg)
                finally:
                    eccodes.codes_grib_multi_support_reset_file(fh)
        except eccodes.CodesInternalError as exc:
            raise DataLossError(
                f"GribFormat: field {len(records)} cannot be decoded ({exc}); "
                "the file is corrupt or truncated"
            ) from exc
        finally:
            eccodes.codes_grib_multi_support_off()
            if os.path.exists(tmp_path):
                os.remove(tmp_path)
        skipped = self._scan_uncovered(payload, spans)
        if skipped and not records:
            raise DataLossError(
                f"GribFormat: no GRIB message found; {len(payload)} bytes are not part of "
                "any readable GRIB message"
            )
        return [{**record, "skipped_bytes": skipped} for record in records]

    async def _encode_full(self, records: Iterable[Mapping[str, Any]]) -> bytes:
        raise NotImplementedError(
            "GribFormat: write is not supported — GRIB encoding requires eccodes"
        )

    @staticmethod
    def _scan_uncovered(payload: bytes, spans: list[tuple[int, int]]) -> list[dict[str, Any]]:
        """Describe the bytes outside *spans*, raising if they hold GRIB data."""
        skipped: list[dict[str, Any]] = []
        end = 0
        for offset, length in [*sorted(spans), (len(payload), 0)]:
            start = end
            while (bufr := GribFormat._find_bufr(payload, start, offset)) is not None:
                GribFormat._add_unknown(payload, start, bufr[0], skipped)
                skipped.append({"offset": bufr[0], "length": bufr[1], "format": "BUFR"})
                start = bufr[0] + bufr[1]
            GribFormat._add_unknown(payload, start, offset, skipped)
            end = max(end, offset + length)
        return skipped

    @staticmethod
    def _find_bufr(payload: bytes, start: int, end: int) -> tuple[int, int] | None:
        """Return ``(offset, length)`` of the first whole BUFR message in the range."""
        position = start
        while (found := payload.find(b"BUFR", position, end)) >= 0:
            length = int.from_bytes(payload[found + 4 : found + 7], "big")
            if 8 <= length <= end - found and payload[found : found + length].endswith(b"7777"):
                return found, length
            position = found + 4
        return None

    @staticmethod
    def _add_unknown(payload: bytes, start: int, end: int, skipped: list[dict[str, Any]]) -> None:
        chunk = payload[start:end]
        if not chunk.strip(b"\x00"):
            return
        # Bulletin wrappers are text; a message eccodes stepped over is binary.
        text = bytes((0, 1, 3, 9, 10, 13, *range(32, 127)))
        if b"GRIB" in chunk or (b"7777" in chunk and chunk.translate(None, text)):
            raise DataLossError(
                f"GribFormat: bytes {start}-{end} hold a damaged GRIB message that is "
                "not part of any readable GRIB message"
            )
        skipped.append({"offset": start, "length": end - start, "format": "unknown"})

    @staticmethod
    def _message_length(payload: bytes, offset: int, msg: Any, eccodes: Any) -> int:
        # For a field of a multi-field GRIB2 message, "totalLength" omits the
        # sibling fields; the indicator section holds the whole message length.
        if payload[offset + 7] == 2:
            return int.from_bytes(payload[offset + 8 : offset + 16], "big")
        return int(eccodes.codes_get(msg, "totalLength"))

    @staticmethod
    def _extract_message(msg: Any, eccodes: Any) -> dict[str, Any]:
        import numpy as np

        # A sentinel no physical field uses; the default (9999) is a real value.
        missing = -1.0e300
        eccodes.codes_set(msg, "missingValue", missing)
        values = np.array(eccodes.codes_get_values(msg), dtype=np.float64)
        values[values == missing] = np.nan

        return {
            "shortName": str(eccodes.codes_get(msg, "shortName")),
            "name": str(eccodes.codes_get(msg, "name")),
            "typeOfLevel": str(eccodes.codes_get(msg, "typeOfLevel")),
            "level": eccodes.codes_get(msg, "level"),
            "stepRange": str(eccodes.codes_get(msg, "stepRange")),
            "values": values.tobytes(),
            "header": GribFormat._extract_header(msg, eccodes),
        }

    @staticmethod
    def _extract_header(msg: Any, eccodes: Any) -> dict[str, Any]:
        header: dict[str, Any] = {}
        for namespace in ("ls", "geography", "time", "mars"):
            iterator = eccodes.codes_keys_iterator_new(msg, namespace)
            try:
                while eccodes.codes_keys_iterator_next(iterator):
                    key = str(eccodes.codes_keys_iterator_get_name(iterator))
                    if eccodes.codes_get_size(msg, key) > 1:
                        header[key] = eccodes.codes_get_array(msg, key).tolist()
                    else:
                        header[key] = eccodes.codes_get(msg, key)
            finally:
                eccodes.codes_keys_iterator_delete(iterator)
        return header

    @staticmethod
    def _write_temp(payload: bytes, suffix: str) -> str:
        # mkstemp creates the file atomically with 0600 perms (no mktemp race).
        fd, tmp_path = tempfile.mkstemp(suffix=suffix)
        try:
            with os.fdopen(fd, "wb") as fh:
                fh.write(payload)
        except BaseException:
            os.remove(tmp_path)
            raise
        return tmp_path
