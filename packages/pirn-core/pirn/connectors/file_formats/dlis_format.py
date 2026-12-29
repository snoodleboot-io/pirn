"""``DlisFormat`` — DLIS (Digital Log Interchange Standard) batch decoder.

DLIS is a complex binary well log format used in the oil & gas industry.
It organises data into logical files, frames, and channels. Writing DLIS
is not supported; use an upstream tool such as ``dlisio`` directly.

Records are emitted as one dict per channel per frame::

    {
        "logical_file":    int,        # index of the logical file in the payload
        "frame_name":      str,
        "channel_name":    str,        # dlisio's label; unique within the frame
        "data":            bytes,      # raw bytes of the channel numpy array
        "dtype":           str,        # numpy dtype string, e.g. "<f4"
        "shape":           list[int],  # (samples, *dimensions)
        "units":           str,
        "skipped_objects": list[str],  # "TYPE:name" of objects no record carries
    }

The records carry curve data only. Static metadata (ORIGIN, PARAMETER, TOOL,
...) and NO-FORMAT binary objects are outside that shape and are named in
``skipped_objects`` for their logical file. Anything that would lose curve data
raises :exc:`~pirn.exceptions.data_loss_error.DataLossError`: encrypted records,
a file ``dlisio`` reports a major or critical problem with, a channel holding
Python objects, or a payload with no frame at all.

Encoding raises :exc:`NotImplementedError`.

Install: ``pip install "pirn-core[dlis]"``.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from pirn.connectors.file_formats.batch_file_format import (
    BatchFileFormat,
)
from pirn.core.optional_dependency import OptionalDependency
from pirn.exceptions.data_loss_error import DataLossError


class DlisFormat(BatchFileFormat):
    """DLIS decoder backed by ``dlisio``. Encoding is not supported."""

    @property
    def name(self) -> str:
        return "dlis"

    async def _decode_full(self, payload: bytes) -> Iterable[Mapping[str, Any]]:
        OptionalDependency.require("dlisio", extra="dlis")
        dlis = OptionalDependency.require("dlisio.dlis", extra="dlis")
        common = OptionalDependency.require("dlisio.common", extra="dlis")
        self._require_no_encrypted_records(payload)
        with tempfile.NamedTemporaryFile(suffix=".dlis", delete=False) as tmp:
            tmp_path = tmp.name
            tmp.write(payload)
        try:
            # By default dlisio only logs a "major" problem and drops what it
            # could not parse.
            handler = common.ErrorHandler(major=common.Actions.RAISE)
            try:
                with dlis.load(tmp_path, error_handler=handler) as files:
                    return self._read_logical_files(files)
            except DataLossError:
                raise
            except (RuntimeError, ValueError, KeyError, OSError) as exc:
                raise DataLossError(f"DlisFormat: file cannot be read completely: {exc}") from exc
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    async def _encode_full(self, records: Iterable[Mapping[str, Any]]) -> bytes:
        raise NotImplementedError("DlisFormat: write is not supported")

    @staticmethod
    def _read_logical_files(files: Any) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        all_skipped: list[str] = []
        for index, logical_file in enumerate(files):
            skipped = sorted(
                f"{obj.type}:{obj.name}"
                for obj in logical_file.find(".*", ".*")
                if obj.type not in ("FILE-HEADER", "FRAME", "CHANNEL")
            )
            all_skipped.extend(skipped)
            for frame in logical_file.frames:
                records.extend(DlisFormat._read_frame(index, frame, skipped))
        if not records:
            raise DataLossError(
                f"DlisFormat: no frame curve data to return; objects present: {all_skipped}"
            )
        return records

    @staticmethod
    def _read_frame(index: int, frame: Any, skipped: list[str]) -> list[dict[str, Any]]:
        curves = frame.curves(strict=False)
        # Column 0 is the synthetic FRAMENO; the rest follow frame.channels.
        labels = frame.dtype(strict=False).names[1:]
        records: list[dict[str, Any]] = []
        for label, channel in zip(labels, frame.channels, strict=True):
            array = curves[label]
            if array.dtype.hasobject:
                raise DataLossError(
                    f"DlisFormat: channel {label!r} of frame {frame.name!r} holds Python "
                    "objects, which have no byte representation"
                )
            records.append(
                {
                    "logical_file": index,
                    "frame_name": str(frame.name),
                    "channel_name": str(label),
                    "data": array.tobytes(),
                    "dtype": array.dtype.str,
                    "shape": list(array.shape),
                    "units": str(channel.units or ""),
                    "skipped_objects": skipped,
                }
            )
        return records

    @staticmethod
    def _require_no_encrypted_records(payload: bytes) -> None:
        """Raise on encrypted segments, which ``dlisio`` skips without a word."""
        position = 0
        while (marker := payload.find(b"\xff\x01", position + 2)) >= 0:
            start = marker - 2
            end = start + int.from_bytes(payload[start:marker], "big")
            segment = marker + 2
            while segment + 4 <= min(end, len(payload)):
                length = int.from_bytes(payload[segment : segment + 2], "big")
                if length < 4:
                    break
                if payload[segment + 2] & 0x10:
                    raise DataLossError(
                        f"DlisFormat: logical record segment at byte {segment} is encrypted"
                    )
                segment += length
            position = max(end, marker)
