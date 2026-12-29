"""Minimal RP66 v1 (DLIS) byte builder for :class:`DlisFormat` fixtures.

``dlisio`` only reads, so the fixtures are assembled record by record here:
a storage unit label, then one visible record per logical record segment.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence


class DlisWriter:
    """Accumulates logical records and renders them as a DLIS file."""

    def __init__(self) -> None:
        self._records: list[bytes] = []

    def file_header(self) -> DlisWriter:
        """Open a new logical file."""
        template = [("SEQUENCE-NUMBER", 20), ("ID", 20)]
        values = [self._ascii("1".rjust(10)), self._ascii("fixture".ljust(65))]
        self._eflr(0, "FILE-HEADER", template, [("0", values)])
        self._eflr(1, "ORIGIN", [("FILE-ID", 20)], [("DEFINING", [self._ascii("fixture")])])
        return self

    def channels(self, specs: Sequence[tuple[str, int, str]]) -> DlisWriter:
        """Declare scalar channels as ``(name, representation code, units)``."""
        template = [("REPRESENTATION-CODE", 15), ("UNITS", 27), ("DIMENSION", 18)]
        objects = [
            (name, [bytes([code]), self._ident(units), self._uvari(1)])
            for name, code, units in specs
        ]
        self._eflr(3, "CHANNEL", template, objects)
        return self

    def frame(self, name: str, channel_names: Sequence[str]) -> DlisWriter:
        """Declare a frame over previously declared channels."""
        refs = b"".join(self._obname(channel) for channel in channel_names)
        body = bytes([0xF0]) + self._ident("FRAME")
        body += bytes([0x34]) + self._ident("CHANNELS") + bytes([23])
        body += bytes([0x70]) + self._obname(name)
        body += bytes([0x29]) + self._uvari(len(channel_names)) + refs
        self._segment(0x80, 4, body)
        return self

    def frame_data(
        self, frame_name: str, number: int, values: bytes, *, encrypted: bool = False
    ) -> DlisWriter:
        """Append one row of frame data (big-endian encoded ``values``)."""
        body = self._obname(frame_name) + self._uvari(number) + values
        self._segment(0x10 if encrypted else 0x00, 0, body)
        return self

    def no_format(self, name: str, payload: bytes) -> DlisWriter:
        """Declare a NO-FORMAT object and attach one opaque data record to it."""
        self._eflr(8, "NO-FORMAT", [("CONSUMER-NAME", 19)], [(name, [self._ident("x")])])
        self._segment(0x00, 1, self._obname(name) + payload)
        return self

    def render(self) -> bytes:
        """Return the complete file."""
        label = b"   1V1.00RECORD08192" + b"fixture".ljust(60)
        return label + b"".join(self._records)

    @staticmethod
    def floats(*values: float) -> bytes:
        return struct.pack(f">{len(values)}f", *values)

    def _eflr(
        self,
        record_type: int,
        set_type: str,
        template: Sequence[tuple[str, int]],
        objects: Sequence[tuple[str, Sequence[bytes]]],
    ) -> None:
        body = bytes([0xF0]) + self._ident(set_type)
        for label, code in template:
            body += bytes([0x34]) + self._ident(label) + bytes([code])
        for name, values in objects:
            body += bytes([0x70]) + self._obname(name)
            for value in values:
                body += bytes([0x21]) + value
        self._segment(0x80, record_type, body)

    def _segment(self, attributes: int, record_type: int, body: bytes) -> None:
        pad = max(12 - len(body), 0)
        if (len(body) + pad) % 2:
            pad += 1
        if pad:
            body += bytes(pad - 1) + bytes([pad])
            attributes |= 0x01
        segment = struct.pack(">HBB", len(body) + 4, attributes, record_type) + body
        self._records.append(struct.pack(">HBB", len(segment) + 4, 0xFF, 1) + segment)

    @staticmethod
    def _uvari(value: int) -> bytes:
        return bytes([value])

    @staticmethod
    def _ident(text: str) -> bytes:
        return bytes([len(text)]) + text.encode("ascii")

    @classmethod
    def _ascii(cls, text: str) -> bytes:
        return cls._uvari(len(text)) + text.encode("ascii")

    @classmethod
    def _obname(cls, name: str) -> bytes:
        return cls._uvari(0) + bytes([0]) + cls._ident(name)
