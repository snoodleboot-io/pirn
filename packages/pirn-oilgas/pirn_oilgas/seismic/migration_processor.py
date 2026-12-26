"""``MigrationProcessor`` — pre- or post-stack migration of a seismic volume.

Not implemented yet. This knot will: migrate a seismic volume to image reflectors at their true
subsurface positions. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - Stolt, R.H. (1978). Migration by Fourier transform. *Geophysics*,
      43(1), 23-48.
    - Gazdag, J. (1978). Wave equation migration with the phase-shift method.
      *Geophysics*, 43(7), 1342-1351.
    - Yilmaz, Ö. (2001). *Seismic Data Analysis*, 2nd ed. SEG, Chapter 4
      (migration methods).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class MigrationProcessor(Knot):
    """Migrate a seismic volume using one of the supported algorithms; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        volume: Knot,
        method: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(volume=volume, method=method, _config=_config, **kwargs)

    async def process(self, volume: SegyVolume, method: str, **_: Any) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: Pre-stack or post-stack seismic volume to migrate.
            method: Migration algorithm: one of ``kirchhoff``, ``rtm``,
                ``phase_shift``, or ``stolt``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        valid_methods: frozenset[str] = frozenset({"kirchhoff", "rtm", "phase_shift", "stolt"})
        if method not in valid_methods:
            raise ValueError(f"MigrationProcessor: method must be one of {sorted(valid_methods)}")
        raise NotImplementedError(
            "MigrationProcessor: not implemented yet (seismic migration (Kirchhoff, RTM, phase-shift "
            "or Stolt) over the trace samples, which a SegyVolume reference does not carry); no "
            "synthetic result is produced"
        )
