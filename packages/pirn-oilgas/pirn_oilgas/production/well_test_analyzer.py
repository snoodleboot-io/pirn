"""``WellTestAnalyzer`` — extract permeability / skin from a well-test pressure series.

Not implemented yet. This knot will: extract permeability, skin and initial pressure from a
well-test pressure series. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - Horner, D.R. (1951). Pressure build-up in wells. *Proc. Third World
      Petroleum Congress*, Section II, 503-523.
    - Matthews, C.S. & Russell, D.G. (1967). *Pressure Buildup and Flow Tests
      in Wells*. SPE Monograph Volume 1.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot

from pirn_oilgas.types.scada_payload import ScadaPayload


class WellTestAnalyzer(Knot):
    """Analyse a pressure-transient test using a configured method; not implemented yet, raises ``NotImplementedError``."""

    def __init__(self, **kwargs: Any) -> None:
        super().__init__(**kwargs)

    async def process(
        self,
        pressure_series: ScadaPayload,
        method: str,
        **_: Any,
    ) -> dict[str, float]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            pressure_series: ScadaPayload of wellbore pressure measurements.
            method: One of ``horner``, ``mdh``, or ``deconvolution``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(pressure_series, ScadaPayload):
            raise TypeError("WellTestAnalyzer: pressure_series must be a ScadaPayload")
        _valid_methods = frozenset({"horner", "mdh", "deconvolution"})
        if method not in _valid_methods:
            raise ValueError(f"WellTestAnalyzer: method must be one of {sorted(_valid_methods)}")
        raise NotImplementedError(
            "WellTestAnalyzer: not implemented yet (Horner/MDH/deconvolution analysis needs the rate "
            "history, fluid properties, net pay and producing time, none of which this knot takes as "
            "inputs); no synthetic result is produced"
        )
