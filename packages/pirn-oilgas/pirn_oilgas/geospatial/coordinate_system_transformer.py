"""``CoordinateSystemTransformer`` — transform an (x, y) record between CRSs.

Not implemented yet. This knot will: reproject a location record between coordinate reference
systems with PROJ (``pyproj``). ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - OGC 01-009, OpenGIS Coordinate Transformation Service Specification.
    - Snyder, J.P. (1987). *Map Projections — A Working Manual*. USGS
      Professional Paper 1395.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class CoordinateSystemTransformer(Knot):
    """Transform a projected (x, y) location from a source to target CRS; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        location: Knot,
        target_crs: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            location=location,
            target_crs=target_crs,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        location: dict[str, Any],
        target_crs: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            location: Source location dict containing ``well_id``, ``x``,
                ``y``, and optionally ``crs``.
            target_crs: Non-empty EPSG or PROJ string identifying the
                target coordinate reference system.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(target_crs, str) or not target_crs:
            raise ValueError("CoordinateSystemTransformer: target_crs must be a non-empty string")
        raise NotImplementedError(
            "CoordinateSystemTransformer: not implemented yet (reprojecting between coordinate "
            "reference systems requires 'pyproj' (PROJ), which is not part of any pirn-oilgas extra);"
            " no synthetic result is produced"
        )
