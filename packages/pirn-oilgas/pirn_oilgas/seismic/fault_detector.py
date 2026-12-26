"""``FaultDetector`` — detect faults from a coherence-style attribute volume.

Not implemented yet. This knot will: threshold a coherence attribute volume into a fault mask.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - Bahorich, M.S. & Farmer, S.L. (1995). 3-D seismic discontinuity for
      faults and stratigraphic features: the coherence cube. *TLE*, 14(10),
      1053-1058.
    - Marfurt, K.J., Kirlin, R.L., Farmer, S.L. & Bahorich, M.S. (1998).
      3-D seismic attributes using a semblance-based coherency algorithm.
      *Geophysics*, 63(4), 1150-1165.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class FaultDetector(Knot):
    """Threshold a coherence / discontinuity attribute to highlight faults; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        attribute_volume: Knot,
        coherence_threshold: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            attribute_volume=attribute_volume,
            coherence_threshold=coherence_threshold,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        attribute_volume: SegyVolume,
        coherence_threshold: float,
        **_: Any,
    ) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            attribute_volume: Coherence or discontinuity attribute volume to threshold.
            coherence_threshold: Threshold in [0, 1]; voxels below this value
                are classified as faults.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(coherence_threshold, (int, float)):
            raise TypeError("FaultDetector: coherence_threshold must be numeric")
        if not 0.0 <= coherence_threshold <= 1.0:
            raise ValueError("FaultDetector: coherence_threshold must lie in [0, 1]")
        raise NotImplementedError(
            "FaultDetector: not implemented yet (thresholding the coherence samples into a fault "
            "mask, which a SegyVolume reference does not carry); no synthetic result is produced"
        )
