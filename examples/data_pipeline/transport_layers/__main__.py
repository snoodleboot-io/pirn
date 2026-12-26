"""Entry point: ``python -m examples.data_pipeline.transport_layers``."""

import asyncio

from examples.data_pipeline.transport_layers.transport_layers_example import (
    TransportLayersExample,
)

if __name__ == "__main__":
    asyncio.run(TransportLayersExample.main())
