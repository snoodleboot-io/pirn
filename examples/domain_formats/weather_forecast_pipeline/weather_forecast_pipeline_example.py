"""Weather forecast pipeline — fan-out over GRIB meteorological fields.

Decodes a set of synthetic GRIB messages (one per meteorological variable),
routes each to a specialist processor running in parallel, then assembles
a human-readable forecast and raises alerts for severe conditions.

Pipeline shape:

    GribDecoder ──► TemperatureProcessor  ──┐
                ──► PressureProcessor     ──┤
                ──► WindProcessor         ──┼──► ForecastAssembler ──► AlertChecker
                ──► HumidityProcessor     ──┘

Working with real GRIB data:

    Replace ``SyntheticForecasts.grib_records()`` with bytes decoded by ``GribFormat``:

        from pirn.connectors.file_formats.grib_format import GribFormat

        fmt = GribFormat()
        records = await fmt.decode(grib_bytes)   # one record per GRIB message

    Each record has: shortName, name, typeOfLevel, level (int|float),
    stepRange (str), values (float64 numpy array as bytes).

Run with:
    uv run python -m examples.domain_formats.weather_forecast_pipeline
"""

from __future__ import annotations

from pathlib import Path

from pirn.backends.sqlite.sqlite_history import SQLiteHistory
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from examples.domain_formats.weather_forecast_pipeline.alert_checker import AlertChecker
from examples.domain_formats.weather_forecast_pipeline.forecast import Forecast
from examples.domain_formats.weather_forecast_pipeline.forecast_assembler import ForecastAssembler
from examples.domain_formats.weather_forecast_pipeline.grib_decoder import GribDecoder
from examples.domain_formats.weather_forecast_pipeline.humidity_processor import HumidityProcessor
from examples.domain_formats.weather_forecast_pipeline.pressure_processor import PressureProcessor
from examples.domain_formats.weather_forecast_pipeline.synthetic_forecasts import SyntheticForecasts
from examples.domain_formats.weather_forecast_pipeline.temperature_processor import (
    TemperatureProcessor,
)
from examples.domain_formats.weather_forecast_pipeline.wind_processor import WindProcessor


class WeatherForecastPipelineExample:
    """Builds the weather forecast tapestry and runs it over each synthetic region."""

    @staticmethod
    def build_tapestry(history=None) -> Tapestry:
        with Tapestry(history=history) as t:
            region = Parameter("region", str, _config=KnotConfig(id="region"))
            raw_records = Parameter("records", list, _config=KnotConfig(id="raw_records"))

            decoded = GribDecoder(
                records=raw_records,
                _config=KnotConfig(id="decoded"),
            )
            temperature = TemperatureProcessor(
                grouped=decoded,
                _config=KnotConfig(id="temperature"),
            )
            pressure = PressureProcessor(
                grouped=decoded,
                _config=KnotConfig(id="pressure"),
            )
            wind = WindProcessor(
                grouped=decoded,
                _config=KnotConfig(id="wind"),
            )
            humidity = HumidityProcessor(
                grouped=decoded,
                temperature=temperature,
                _config=KnotConfig(id="humidity"),
            )
            assembled = ForecastAssembler(
                region=region,
                temperature=temperature,
                pressure=pressure,
                wind=wind,
                humidity=humidity,
                _config=KnotConfig(id="assembled"),
            )
            AlertChecker(
                forecast=assembled,
                _config=KnotConfig(id="forecast"),
            )
        return t

    @staticmethod
    async def main() -> None:
        """Forecast every synthetic region and print the reports."""
        history = SQLiteHistory(path=str(Path(__file__).resolve().parents[2] / "pirn.db"))
        t = WeatherForecastPipelineExample.build_tapestry(history=history)

        print("\n── Weather Forecast Pipeline ──\n")

        for region in SyntheticForecasts.regions():
            records = SyntheticForecasts.grib_records(region)
            req = RunRequest(parameters={"region": region, "records": records})
            r = await t.run(req)
            if not r.succeeded:
                exc = r.exceptions[0]
                print(f"  FAILED ({exc.knot_id}): {exc.message[:80]}")
                continue
            forecast: Forecast = r.outputs["forecast"]
            print(forecast.report())
            print()
