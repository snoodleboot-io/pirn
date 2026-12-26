"""``StaticCorrection`` — apply elevation / weathering static corrections.

Not implemented yet. This knot will: apply elevation and weathering static corrections to a
seismic gather. ``process()`` validates its inputs and then raises ``NotImplementedError``; no
synthetic result is produced.

References:
    - Cox, M. (1999). *Static Corrections for Seismic Reflection Surveys*.
      SEG, Chapter 2 (field statics and datum corrections).
    - Yilmaz, Ö. (2001). *Seismic Data Analysis*, 2nd ed. SEG, Chapter 3
      (static corrections).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class StaticCorrection(Knot):
    """Apply elevation / weathering statics to a gather or volume; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        gather: Knot,
        datum_elevation_m: Knot | float,
        replacement_velocity_m_s: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            gather=gather,
            datum_elevation_m=datum_elevation_m,
            replacement_velocity_m_s=replacement_velocity_m_s,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        gather: SegyVolume,
        datum_elevation_m: float,
        replacement_velocity_m_s: float,
        **_: Any,
    ) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            gather: Seismic gather or volume to apply static corrections to.
            datum_elevation_m: Target datum elevation in metres (may be any real number).
            replacement_velocity_m_s: Positive replacement velocity in metres per second.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(datum_elevation_m, (int, float)):
            raise TypeError("StaticCorrection: datum_elevation_m must be numeric")
        if not isinstance(replacement_velocity_m_s, (int, float)):
            raise TypeError("StaticCorrection: replacement_velocity_m_s must be numeric")
        if replacement_velocity_m_s <= 0.0:
            raise ValueError("StaticCorrection: replacement_velocity_m_s must be positive")
        raise NotImplementedError(
            "StaticCorrection: not implemented yet (applying elevation and weathering time shifts to "
            "trace samples, which a SegyVolume reference does not carry); no synthetic result is "
            "produced"
        )
