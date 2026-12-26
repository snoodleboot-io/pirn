"""``ProductionTestValidator`` — validate a multi-rate production-test record.

Not implemented yet. This knot will: validate a multi-rate production test against absolute oil,
gas and water rate bounds. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - API RP 19B — Evaluation of Well Perforations.
    - SPE-110142-MS — Production testing guidelines for multi-rate well tests.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.scada_payload import ScadaPayload


class ProductionTestValidator(Knot):
    """Validate a production-test series against absolute rate bounds; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        series: Knot,
        max_oil_rate_bopd: Knot | float,
        max_gas_rate_mscfd: Knot | float,
        max_water_rate_bwpd: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            series=series,
            max_oil_rate_bopd=max_oil_rate_bopd,
            max_gas_rate_mscfd=max_gas_rate_mscfd,
            max_water_rate_bwpd=max_water_rate_bwpd,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        series: ScadaPayload,
        max_oil_rate_bopd: float,
        max_gas_rate_mscfd: float,
        max_water_rate_bwpd: float,
        **_: Any,
    ) -> ScadaPayload:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            series: ScadaPayload containing multi-rate production test data
                to validate against the configured rate bounds.
            max_oil_rate_bopd: Positive maximum allowable oil rate in BOPD.
            max_gas_rate_mscfd: Positive maximum allowable gas rate in MSCFD.
            max_water_rate_bwpd: Positive maximum allowable water rate in BWPD.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("max_oil_rate_bopd", max_oil_rate_bopd),
            ("max_gas_rate_mscfd", max_gas_rate_mscfd),
            ("max_water_rate_bwpd", max_water_rate_bwpd),
        ):
            if not isinstance(value, (int, float)):
                raise TypeError(f"ProductionTestValidator: {label} must be numeric")
            if value <= 0.0:
                raise ValueError(f"ProductionTestValidator: {label} must be positive")
        raise NotImplementedError(
            "ProductionTestValidator: not implemented yet (a ScadaPayload carries a single sensor "
            "channel, so checking oil, gas and water rates against their bounds needs one labelled "
            "series per fluid); no synthetic result is produced"
        )
