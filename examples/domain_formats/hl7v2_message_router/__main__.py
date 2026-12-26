"""Entry point: ``python -m examples.domain_formats.hl7v2_message_router``."""

import asyncio

from examples.domain_formats.hl7v2_message_router.hl7v2_message_router_example import (
    Hl7v2MessageRouterExample,
)

if __name__ == "__main__":
    asyncio.run(Hl7v2MessageRouterExample.main())
