"""Entry point: ``python -m examples.domain_formats.weather_forecast_pipeline``."""

import asyncio

from examples.domain_formats.weather_forecast_pipeline.weather_forecast_pipeline_example import (
    WeatherForecastPipelineExample,
)

if __name__ == "__main__":
    asyncio.run(WeatherForecastPipelineExample.main())
