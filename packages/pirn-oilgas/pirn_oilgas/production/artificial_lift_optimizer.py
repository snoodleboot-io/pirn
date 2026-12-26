"""``ArtificialLiftOptimizer`` — recommend a lift-system operating point.

Not implemented yet. This knot will: optimise the operating point of an artificial-lift system
from a performance model fitted to well data. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - Vogel, J.V. (1968). Inflow performance relationships for solution-gas
      drive wells. *JPT*, 20(1), 83-92. SPE-1476-PA.
    - Lea, J.F., Nickens, H.V. & Wells, M.R. (2008). *Gas Well Deliquification*,
      2nd ed. Gulf Professional Publishing, Chapter 3.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.scada_payload import ScadaPayload


class ArtificialLiftOptimizer(Knot):
    """Recommend an operating point for a configured artificial-lift system; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        production: Knot,
        lift_type: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            production=production,
            lift_type=lift_type,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        production: ScadaPayload,
        lift_type: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            production: ScadaPayload of current production rates used to
                derive the recommended operating setpoint.
            lift_type: One of ``esp``, ``gas_lift``, ``rod_pump``, ``pcp``,
                or ``jet_pump``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(production, ScadaPayload):
            raise TypeError("ArtificialLiftOptimizer: production must be a ScadaPayload")
        _valid_lift_types: frozenset[str] = frozenset(
            {"esp", "gas_lift", "rod_pump", "pcp", "jet_pump"}
        )
        if lift_type not in _valid_lift_types:
            raise ValueError(
                f"ArtificialLiftOptimizer: lift_type must be one of {sorted(_valid_lift_types)}"
            )
        raise NotImplementedError(
            "ArtificialLiftOptimizer: not implemented yet (a lift-system performance model (nodal "
            "analysis per lift type) fitted to well data); no synthetic result is produced"
        )
