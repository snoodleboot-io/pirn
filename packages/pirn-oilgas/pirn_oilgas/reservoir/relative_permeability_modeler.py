"""``RelativePermeabilityModeler`` — fit a relative-permeability model to a PVT table.

Not implemented yet. This knot will: fit a relative-permeability model (Corey, Brooks-Corey,
LET, Stone) to measured saturation-function data. ``process()`` validates its inputs and then
raises ``NotImplementedError``; no synthetic result is produced.

References:
    - Corey, A.T. (1954). The interrelation between gas and oil relative
      permeabilities. *Producers Monthly*, 19(1), 38-41.
    - Brooks, R.H. & Corey, A.T. (1964). *Hydraulic Properties of Porous
      Media*. Colorado State University Hydrology Paper No. 3.
    - Stone, H.L. (1970). Probability model for estimating three-phase
      relative permeability. *JPT*, 22(2), 214-218. SPE-2116-PA.
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.pvt_table import PVTTable


class RelativePermeabilityModeler(Knot):
    """Fit a kr / Sw model and return the resulting parameter table; not implemented yet, raises ``NotImplementedError``."""

    valid_methods: ClassVar[frozenset[str]] = frozenset(
        {"corey", "brooks_corey", "lett", "stone1", "stone2"}
    )

    def __init__(
        self,
        *,
        pvt: Knot,
        method: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(pvt=pvt, method=method, _config=_config, **kwargs)

    async def process(self, pvt: PVTTable, method: str, **_: Any) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            pvt: PVT table providing fluid-property context for the kr model.
            method: One of ``corey``, ``brooks_corey``, ``lett``, ``stone1``,
                or ``stone2``.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if method not in self.valid_methods:
            raise ValueError(
                f"RelativePermeabilityModeler: method must be one of {sorted(self.valid_methods)}"
            )
        raise NotImplementedError(
            "RelativePermeabilityModeler: not implemented yet (fitting kr curves needs measured "
            "relative-permeability or saturation-function data, which a PVT table does not contain); "
            "no synthetic result is produced"
        )
