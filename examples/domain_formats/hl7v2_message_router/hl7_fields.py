"""``Hl7Fields`` — safe positional access to an HL7 segment's fields.

Part of the ``examples.domain_formats.hl7v2_message_router`` example.
"""

from __future__ import annotations


class Hl7Fields:
    """Index into a segment's ``fields`` list with a default for missing positions."""

    @staticmethod
    def get(fields: list[str], idx: int, default: str = "") -> str:
        return fields[idx] if idx < len(fields) else default
