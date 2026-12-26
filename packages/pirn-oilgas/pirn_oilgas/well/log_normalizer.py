"""``LogNormalizer`` — depth-resample and unit-normalise a LAS curve set.

Not implemented yet. This knot will: resample LAS curves onto a uniform depth grid and unit.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - LAS 2.0 File Format Standard (1992), Canadian Well Logging Society
      (depth reference and unit conventions).
    - Luthi, S.M. (2001). *Geological Well Logs*. Springer, Chapter 2
      (log depth registration and resampling).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.las_payload import LASPayload


class LogNormalizer(Knot):
    """Resample LAS curves onto a uniform depth grid and normalise units; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        payload: Knot,
        target_depth_step: Knot | float,
        target_depth_unit: Knot | str = "m",
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            payload=payload,
            target_depth_step=target_depth_step,
            target_depth_unit=target_depth_unit,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        payload: LASPayload,
        target_depth_step: float,
        target_depth_unit: str = "m",
        **_: Any,
    ) -> LASPayload:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            payload: LASPayload whose curves are resampled to the configured depth step.
            target_depth_step: Positive depth sampling step for the output grid.
            target_depth_unit: Target depth unit; must be ``'m'`` or ``'ft'`` (default ``'m'``).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(target_depth_step, (int, float)):
            raise TypeError("LogNormalizer: target_depth_step must be numeric")
        if target_depth_step <= 0.0:
            raise ValueError("LogNormalizer: target_depth_step must be positive")
        if target_depth_unit not in ("m", "ft"):
            raise ValueError("LogNormalizer: target_depth_unit must be 'm' or 'ft'")
        raise NotImplementedError(
            "LogNormalizer: not implemented yet (resampling every curve onto the target depth grid by"
            " interpolation against the LAS depth axis, which LASPayload does not identify); no "
            "synthetic result is produced"
        )
