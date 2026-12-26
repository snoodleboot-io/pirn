"""``SyntheticForecasts`` — deterministic synthetic GRIB records for the weather example."""

from __future__ import annotations

import hashlib
import random
import struct
from typing import ClassVar

from examples.domain_formats.weather_forecast_pipeline.grib_record import GribRecord


class SyntheticForecasts:
    """Builds seeded GRIB records and names the regions the example forecasts."""

    _regions: ClassVar[tuple[str, ...]] = (
        "North Atlantic (56°N, 20°W)",
        "Mediterranean Basin (40°N, 15°E)",
        "Siberian High (55°N, 90°E)",
        "Gulf Coast (30°N, 90°W)",
    )

    @classmethod
    def regions(cls) -> tuple[str, ...]:
        """Return the region names the example processes."""
        return cls._regions

    @staticmethod
    def rng(region: str, extra: str = "") -> random.Random:
        """Return a random generator seeded from the region and a purpose tag."""
        key = f"{region}|{extra}"
        seed = int(hashlib.md5(key.encode()).hexdigest(), 16) % (2**32)
        return random.Random(seed)

    @staticmethod
    def float64_bytes(values: list[float]) -> bytes:
        return struct.pack(f">{len(values)}d", *values)

    @staticmethod
    def grib_records(region: str) -> list[GribRecord]:
        """Return synthetic GRIB records shaped like GribFormat output.

        Covers: 2m temperature (multi-level), mean sea level pressure,
        10m u/v wind components, and 2m relative humidity.
        """
        rng = SyntheticForecasts.rng(region)

        base_temp_k = 273.15 + rng.uniform(-5, 25)
        mslp_pa = rng.uniform(98000, 103000)
        u_wind = rng.uniform(-15, 15)
        v_wind = rng.uniform(-15, 15)
        rh = rng.uniform(40, 95)

        grid_size = 50
        records: list[GribRecord] = []

        for level in [2, 850, 500]:
            temp_k = base_temp_k - (level * 0.006 if level > 2 else 0)
            values = [temp_k + rng.gauss(0, 1) for _ in range(grid_size)]
            records.append(
                GribRecord(
                    short_name="2t" if level == 2 else "t",
                    name="2 metre temperature" if level == 2 else "Temperature",
                    type_of_level="heightAboveGround" if level == 2 else "isobaricInhPa",
                    level=float(level),
                    step_range="0",
                    values=SyntheticForecasts.float64_bytes(values),
                )
            )

        records.append(
            GribRecord(
                short_name="msl",
                name="Mean sea level pressure",
                type_of_level="meanSea",
                level=0.0,
                step_range="0",
                values=SyntheticForecasts.float64_bytes(
                    [mslp_pa + rng.gauss(0, 50) for _ in range(grid_size)]
                ),
            )
        )

        records.append(
            GribRecord(
                short_name="10u",
                name="10 metre U wind component",
                type_of_level="heightAboveGround",
                level=10.0,
                step_range="0",
                values=SyntheticForecasts.float64_bytes(
                    [u_wind + rng.gauss(0, 2) for _ in range(grid_size)]
                ),
            )
        )
        records.append(
            GribRecord(
                short_name="10v",
                name="10 metre V wind component",
                type_of_level="heightAboveGround",
                level=10.0,
                step_range="0",
                values=SyntheticForecasts.float64_bytes(
                    [v_wind + rng.gauss(0, 2) for _ in range(grid_size)]
                ),
            )
        )

        records.append(
            GribRecord(
                short_name="2r",
                name="2 metre relative humidity",
                type_of_level="heightAboveGround",
                level=2.0,
                step_range="0",
                values=SyntheticForecasts.float64_bytes(
                    [rh + rng.gauss(0, 3) for _ in range(grid_size)]
                ),
            )
        )

        return records
