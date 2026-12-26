"""``ReferenceRanges`` — normal biomarker ranges for the lab batch example."""

from typing import ClassVar


class ReferenceRanges:
    """Fixed lower/upper reference bounds per biomarker."""

    bounds: ClassVar[dict[str, tuple[float, float]]] = {
        "haemoglobin": (120.0, 180.0),  # g/L
        "white_cells": (4.0, 11.0),  # x10^9/L
        "platelets": (150.0, 400.0),  # x10^9/L
        "creatinine": (60.0, 110.0),  # µmol/L
        "glucose": (3.9, 6.1),  # mmol/L
    }
