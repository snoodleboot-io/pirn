"""``FrequencyDecomposer`` — decompose a volume into frequency sub-bands.

Not implemented yet. This knot will: decompose a seismic volume into frequency-band sub-volumes.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - Partyka, G., Gridley, J. & Lopez, J. (1999). Interpretational
      applications of spectral decomposition in reservoir characterisation.
      *TLE*, 18(3), 353-360.
    - Liu, J. & Marfurt, K.J. (2007). Instantaneous spectral attributes to
      support seismic interpretation. *Geophysics*, 72(2), P23-P35.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class FrequencyDecomposer(Knot):
    """Decompose a seismic volume into a configured set of frequency bands; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        volume: Knot,
        center_frequencies_hz: Knot | Sequence[float],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            volume=volume,
            center_frequencies_hz=center_frequencies_hz,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        volume: SegyVolume,
        center_frequencies_hz: Sequence[float],
        **_: Any,
    ) -> tuple[SegyVolume, ...]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: 3-D seismic volume to decompose into frequency bands.
            center_frequencies_hz: Non-empty sequence of positive centre
                frequencies in Hz.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        freq_tuple = tuple(center_frequencies_hz)
        if not freq_tuple:
            raise ValueError("FrequencyDecomposer: center_frequencies_hz must be non-empty")
        for f in freq_tuple:
            if not isinstance(f, (int, float)) or f <= 0.0:
                raise ValueError("FrequencyDecomposer: every centre frequency must be positive")
        raise NotImplementedError(
            "FrequencyDecomposer: not implemented yet (spectral decomposition (e.g. short-time "
            "Fourier or continuous wavelet transform) over the trace samples, which a SegyVolume "
            "reference does not carry); no synthetic result is produced"
        )
