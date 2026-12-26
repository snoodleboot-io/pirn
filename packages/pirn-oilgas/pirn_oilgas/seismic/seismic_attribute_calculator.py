"""``SeismicAttributeCalculator`` — compute a named seismic attribute volume.

Not implemented yet. This knot will: compute a seismic attribute volume from an input volume.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - Taner, M.T., Koehler, F. & Sheriff, R.E. (1979). Complex seismic trace
      analysis. *Geophysics*, 44(6), 1041-1063.
    - Chopra, S. & Marfurt, K.J. (2005). Seismic attributes — a historical
      perspective. *Geophysics*, 70(5), 3SO-28SO.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class SeismicAttributeCalculator(Knot):
    """Compute a single attribute volume (envelope, instantaneous freq, ...); not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        volume: Knot,
        attribute: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(volume=volume, attribute=attribute, _config=_config, **kwargs)

    async def process(self, volume: SegyVolume, attribute: str, **_: Any) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: Input seismic volume from which to compute the attribute.
            attribute: Attribute name; must be one of ``envelope``,
                ``instantaneous_phase``, ``instantaneous_frequency``,
                ``coherence``, ``rms_amplitude``, or ``sweetness``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        valid_attributes: frozenset[str] = frozenset(
            {
                "envelope",
                "instantaneous_phase",
                "instantaneous_frequency",
                "coherence",
                "rms_amplitude",
                "sweetness",
            }
        )
        if attribute not in valid_attributes:
            raise ValueError(
                f"SeismicAttributeCalculator: attribute must be one of {sorted(valid_attributes)}"
            )
        raise NotImplementedError(
            "SeismicAttributeCalculator: not implemented yet (computing the attribute (e.g. Hilbert-"
            "transform envelope and phase, coherence) over the trace samples, which a SegyVolume "
            "reference does not carry); no synthetic result is produced"
        )
