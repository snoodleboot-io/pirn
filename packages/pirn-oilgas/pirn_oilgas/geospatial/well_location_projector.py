"""``WellLocationProjector`` — project a well's surface location onto a CRS.

Not implemented yet. This knot will: project a WGS-84 longitude/latitude into the target CRS
with PROJ (``pyproj``). ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - Snyder, J.P. (1987). *Map Projections — A Working Manual*. USGS
      Professional Paper 1395, pp. 56-64.
    - EPSG Geodetic Parameter Registry: https://epsg.org
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class WellLocationProjector(Knot):
    """Project a (lon, lat) surface location into a configured CRS; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        well_id: Knot | str,
        longitude_deg: Knot | float,
        latitude_deg: Knot | float,
        target_crs: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            well_id=well_id,
            longitude_deg=longitude_deg,
            latitude_deg=latitude_deg,
            target_crs=target_crs,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        well_id: str,
        longitude_deg: float,
        latitude_deg: float,
        target_crs: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            well_id: Non-empty well identifier string.
            longitude_deg: Longitude in decimal degrees; must lie in [-180, 180].
            latitude_deg: Latitude in decimal degrees; must lie in [-90, 90].
            target_crs: Non-empty CRS identifier string.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(well_id, str) or not well_id:
            raise ValueError("WellLocationProjector: well_id must be a non-empty string")
        if not isinstance(longitude_deg, (int, float)):
            raise TypeError("WellLocationProjector: longitude_deg must be numeric")
        if not -180.0 <= longitude_deg <= 180.0:
            raise ValueError("WellLocationProjector: longitude_deg must lie in [-180, 180]")
        if not isinstance(latitude_deg, (int, float)):
            raise TypeError("WellLocationProjector: latitude_deg must be numeric")
        if not -90.0 <= latitude_deg <= 90.0:
            raise ValueError("WellLocationProjector: latitude_deg must lie in [-90, 90]")
        if not isinstance(target_crs, str) or not target_crs:
            raise ValueError("WellLocationProjector: target_crs must be a non-empty string")
        raise NotImplementedError(
            "WellLocationProjector: not implemented yet (projecting WGS-84 longitude/latitude into "
            "the target CRS requires 'pyproj' (PROJ), which is not part of any pirn-oilgas extra); no"
            " synthetic result is produced"
        )
