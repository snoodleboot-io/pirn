"""``SeparatorTestProcessor`` — process separator test data to compute GOR, WOR, and shrinkage factors.

Not implemented yet. This knot will: compute GOR, WOR and the oil shrinkage factor from
separator test data. ``process()`` validates its inputs and then raises ``NotImplementedError``;
no synthetic result is produced.

References:
    - Standing, M.B. (1977). *Volumetric and Phase Behavior of Oil Field
      Hydrocarbon Systems*, 9th printing. SPE, Dallas.
    - API MPMS Chapter 12.2 — Calculation of Petroleum Quantities, Lease
      Automatic Custody Transfer (LACT) and Tank Gauging.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot


class SeparatorTestProcessor(Knot):
    """Compute GOR, WOR, and oil shrinkage factor from separator test measurements; not implemented yet, raises ``NotImplementedError``."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    async def process(
        self,
        test_data: dict[str, Any],
        separator_stages: int,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            test_data: Dict with ``oil_rate_bopd``, ``gas_rate_mmscfd``,
                ``water_rate_bwpd``, ``separator_pressure_psig``,
                and ``separator_temp_f``.
            separator_stages: Number of separator stages; must be 1, 2, or 3.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(separator_stages, int):
            raise TypeError("SeparatorTestProcessor: separator_stages must be an int")
        if separator_stages not in {1, 2, 3}:
            raise ValueError("SeparatorTestProcessor: separator_stages must be 1, 2, or 3")
        if not isinstance(test_data, dict):
            raise TypeError("SeparatorTestProcessor: test_data must be a dict")
        if "oil_rate_bopd" not in test_data:
            raise ValueError(
                "SeparatorTestProcessor: required field 'oil_rate_bopd' missing from input"
            )
        if "gas_rate_mmscfd" not in test_data:
            raise ValueError(
                "SeparatorTestProcessor: required field 'gas_rate_mmscfd' missing from input"
            )
        if "water_rate_bwpd" not in test_data:
            raise ValueError(
                "SeparatorTestProcessor: required field 'water_rate_bwpd' missing from input"
            )
        raise NotImplementedError(
            "SeparatorTestProcessor: not implemented yet (the oil shrinkage factor needs stock-tank "
            "and separator volumes from a flash calculation or lab report); no synthetic result is "
            "produced"
        )
