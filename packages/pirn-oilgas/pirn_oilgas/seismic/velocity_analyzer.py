"""``VelocityAnalyzer`` — semblance-style velocity picking on a gather.

Not implemented yet. This knot will: pick the stacking velocity from a CMP gather by semblance
analysis. ``process()`` validates its inputs and then raises ``NotImplementedError``; no
synthetic result is produced.

References:
    - Taner, M.T. & Koehler, F. (1969). Velocity spectra — digital computer
      derivation and applications of velocity functions. *Geophysics*,
      34(6), 859-881.
    - Yilmaz, Ö. (2001). *Seismic Data Analysis*, 2nd ed. SEG, Chapter 3
      (velocity analysis and semblance).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class VelocityAnalyzer(Knot):
    """Pick a stacking velocity from a CMP gather.

    The output will be a stacking velocity in metres per second from a
    semblance scan. Not implemented yet: ``process()`` raises
    ``NotImplementedError``.
    """

    def __init__(
        self,
        *,
        gather: Knot,
        initial_velocity_m_s: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            gather=gather,
            initial_velocity_m_s=initial_velocity_m_s,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        gather: SegyVolume,
        initial_velocity_m_s: float,
        **_: Any,
    ) -> float:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            gather: CMP gather from which to pick the stacking velocity.
            initial_velocity_m_s: Positive initial velocity guess for the scan (m/s).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(initial_velocity_m_s, (int, float)):
            raise TypeError("VelocityAnalyzer: initial_velocity_m_s must be numeric")
        if initial_velocity_m_s <= 0.0:
            raise ValueError("VelocityAnalyzer: initial_velocity_m_s must be positive")
        raise NotImplementedError(
            "VelocityAnalyzer: not implemented yet (semblance velocity analysis over the traces of a "
            "CMP gather, which a SegyVolume reference does not carry); no synthetic result is "
            "produced"
        )
