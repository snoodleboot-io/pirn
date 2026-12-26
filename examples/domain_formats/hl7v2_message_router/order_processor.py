"""``OrderProcessor`` — part of the ``examples.domain_formats.hl7v2_message_router`` example."""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.nodes.sub_tapestry import SubTapestry

from examples.domain_formats.hl7v2_message_router.hl7_message import Hl7Message
from examples.domain_formats.hl7v2_message_router.knots import (
    parse_order,
    validate_order,
)


class OrderProcessor(SubTapestry):
    """Inner pipeline: parse OBR → validate order completeness."""

    async def process(self, message: Hl7Message, **_: Any) -> Knot:
        p = Parameter("message", Hl7Message, default=message, _config=KnotConfig(id="msg"))
        parsed = parse_order(message=p, _config=KnotConfig(id="parsed"))
        return validate_order(order=parsed, _config=KnotConfig(id="validated"))
