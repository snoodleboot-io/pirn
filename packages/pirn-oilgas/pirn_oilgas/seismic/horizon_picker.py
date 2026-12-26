"""``HorizonPicker`` — auto-pick a seed horizon through a seismic volume.

Not implemented yet. This knot will: auto-pick a horizon through a seismic volume from a seed
location. ``process()`` validates its inputs and then raises ``NotImplementedError``; no
synthetic result is produced.

References:
    - Dalley, R.M. et al. (1989). Dip and azimuth displays for 3D seismic
      interpretation. *First Break*, 7(3), 86-95.
    - Tingdahl, K.M. & de Rooij, M. (2005). Semi-automatic detection of faults
      in 3D seismic data. *Geophysical Prospecting*, 53(4), 533-542.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class HorizonPicker(Knot):
    """Auto-pick a horizon through a volume from a seed inline / xline; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        volume: Knot,
        horizon_name: Knot | str,
        seed_inline: Knot | int,
        seed_xline: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            volume=volume,
            horizon_name=horizon_name,
            seed_inline=seed_inline,
            seed_xline=seed_xline,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        volume: SegyVolume,
        horizon_name: str,
        seed_inline: int,
        seed_xline: int,
        **_: Any,
    ) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            volume: 3-D seismic volume to auto-pick the horizon through.
            horizon_name: Non-empty name identifying the horizon.
            seed_inline: Non-negative inline index for the seed pick.
            seed_xline: Non-negative crossline index for the seed pick.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(horizon_name, str) or not horizon_name:
            raise ValueError("HorizonPicker: horizon_name must be a non-empty string")
        if not isinstance(seed_inline, int) or seed_inline < 0:
            raise ValueError("HorizonPicker: seed_inline must be a non-negative integer")
        if not isinstance(seed_xline, int) or seed_xline < 0:
            raise ValueError("HorizonPicker: seed_xline must be a non-negative integer")
        raise NotImplementedError(
            "HorizonPicker: not implemented yet (auto-tracking a horizon through the trace samples "
            "from the seed pick, which a SegyVolume reference does not carry); no synthetic result is"
            " produced"
        )
