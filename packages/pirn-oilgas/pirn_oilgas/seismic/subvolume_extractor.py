"""``SubvolumeExtractor`` — crop a seismic volume to a sub-cube of interest.

Not implemented yet. This knot will: crop a seismic volume to inline, crossline and sample
bounds. ``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic
result is produced.

References:
    - Liner, C.L. (2004). *Elements of 3D Seismology*, 2nd ed. PennWell,
      Chapter 2 (3-D survey geometry and sub-volume extraction).
    - Brown, A.R. (2011). *Interpretation of Three-Dimensional Seismic Data*,
      7th ed. SEG/AAPG Memoir 42, Chapter 2 (3-D data volumes).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class SubvolumeExtractor(Knot):
    """Extract a 3-D sub-cube from a parent volume; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        volume: Knot,
        inline_start: Knot | int,
        inline_end: Knot | int,
        xline_start: Knot | int,
        xline_end: Knot | int,
        sample_start: Knot | int,
        sample_end: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            volume=volume,
            inline_start=inline_start,
            inline_end=inline_end,
            xline_start=xline_start,
            xline_end=xline_end,
            sample_start=sample_start,
            sample_end=sample_end,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        volume: SegyVolume,
        inline_start: int,
        inline_end: int,
        xline_start: int,
        xline_end: int,
        sample_start: int,
        sample_end: int,
        **_: Any,
    ) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: 3-D seismic volume to crop.
            inline_start: Non-negative start inline index (inclusive).
            inline_end: Non-negative end inline index (exclusive); must exceed ``inline_start``.
            xline_start: Non-negative start crossline index (inclusive).
            xline_end: Non-negative end crossline index (exclusive); must exceed ``xline_start``.
            sample_start: Non-negative start sample index (inclusive).
            sample_end: Non-negative end sample index (exclusive); must exceed ``sample_start``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("inline_start", inline_start),
            ("inline_end", inline_end),
            ("xline_start", xline_start),
            ("xline_end", xline_end),
            ("sample_start", sample_start),
            ("sample_end", sample_end),
        ):
            if not isinstance(value, int) or value < 0:
                raise ValueError(f"SubvolumeExtractor: {label} must be a non-negative integer")
        if inline_end <= inline_start:
            raise ValueError("SubvolumeExtractor: inline_end must exceed inline_start")
        if xline_end <= xline_start:
            raise ValueError("SubvolumeExtractor: xline_end must exceed xline_start")
        if sample_end <= sample_start:
            raise ValueError("SubvolumeExtractor: sample_end must exceed sample_start")
        raise NotImplementedError(
            "SubvolumeExtractor: not implemented yet (cropping the trace sample buffer (a SegyVolume "
            "reference carries only shape metadata) with 'segyio' (pirn-oilgas[oilgas])); no "
            "synthetic result is produced"
        )
