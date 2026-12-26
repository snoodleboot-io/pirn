"""``CmpGatherExtractor`` — extract a common-mid-point gather from a volume.

Not implemented yet. This knot will: extract the CMP gather at an inline/crossline location from
a SEG-Y volume. ``process()`` validates its inputs and then raises ``NotImplementedError``; no
synthetic result is produced.

References:
    - Sheriff, R.E. & Geldart, L.P. (1995). *Exploration Seismology*, 2nd ed.
      Cambridge University Press, Chapter 7 (CMP method).
    - Yilmaz, Ö. (2001). *Seismic Data Analysis*, 2nd ed. SEG, Chapter 1
      (CMP stacking).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class CmpGatherExtractor(Knot):
    """Extract a CMP gather from a 3-D :class:`SegyVolume`.

    The output is itself a :class:`SegyVolume` reference describing the
    extracted sub-cube (still 3-D but folded along the offset axis).
    """

    def __init__(
        self,
        *,
        volume: Knot,
        cmp_inline: Knot | int,
        cmp_xline: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            volume=volume,
            cmp_inline=cmp_inline,
            cmp_xline=cmp_xline,
            _config=_config,
            **kwargs,
        )

    async def process(
        self, volume: SegyVolume, cmp_inline: int, cmp_xline: int, **_: Any
    ) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: Source 3-D SEG-Y volume to extract the CMP gather from.
            cmp_inline: Non-negative inline index of the CMP gather.
            cmp_xline: Non-negative crossline index of the CMP gather.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(cmp_inline, int) or cmp_inline < 0:
            raise ValueError("CmpGatherExtractor: cmp_inline must be a non-negative integer")
        if not isinstance(cmp_xline, int) or cmp_xline < 0:
            raise ValueError("CmpGatherExtractor: cmp_xline must be a non-negative integer")
        raise NotImplementedError(
            "CmpGatherExtractor: not implemented yet (extracting the traces of a CMP gather from the "
            "sample buffer with 'segyio' (pirn-oilgas[oilgas]); a SegyVolume reference carries no "
            "samples); no synthetic result is produced"
        )
