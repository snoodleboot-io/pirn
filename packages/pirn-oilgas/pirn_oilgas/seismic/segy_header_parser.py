"""``SegyHeaderParser`` — parse trace headers out of a :class:`SegyVolume`.

Not implemented yet. This knot will: parse a representative trace header from a SEG-Y volume.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - SEG Technical Standards Committee (2017). *SEG-Y_r2.0 Data Exchange
      Format*. Society of Exploration Geophysicists (trace header byte
      positions).
    - Barry, K.M., Cavers, D.A. & Kneale, C.W. (1975). Recommended standards
      for digital tape formats. *Geophysics*, 40(2), 344-352.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.parsed_trace_header import ParsedTraceHeader
from pirn_oilgas.types.segy_volume import SegyVolume


class SegyHeaderParser(Knot):
    """Parse a single representative trace header from the volume.

    Not implemented yet: ``process()`` raises ``NotImplementedError``. The
    real knot will read the trace headers with ``segyio`` so downstream knots
    can reason about CRS units and inline / xline numbering.
    """

    def __init__(
        self,
        *,
        volume: Knot,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(volume=volume, _config=_config, **kwargs)

    async def process(self, volume: SegyVolume, **_: Any) -> ParsedTraceHeader:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: SEG-Y volume from which to read the representative trace header.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        raise NotImplementedError(
            "SegyHeaderParser: not implemented yet (reading the trace headers from the SEG-Y file "
            "with 'segyio' (pirn-oilgas[oilgas]); a SegyVolume reference carries no headers); no "
            "synthetic result is produced"
        )
