"""``StackProcessor`` — sum traces in a CMP gather to produce a stacked trace.

Not implemented yet. This knot will: stack an NMO-corrected CMP gather into a single trace.
``process()`` validates its inputs and then raises ``NotImplementedError``; no synthetic result
is produced.

References:
    - Mayne, W.H. (1962). Common reflection point horizontal data stacking
      techniques. *Geophysics*, 27(6), 927-938.
    - Yilmaz, Ö. (2001). *Seismic Data Analysis*, 2nd ed. SEG, Chapter 3
      (CMP stacking).
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.segy_volume import SegyVolume


class StackProcessor(Knot):
    """Stack a corrected CMP gather to a single (inline, xline) trace volume; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        gather: Knot,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(gather=gather, _config=_config, **kwargs)

    async def process(self, gather: SegyVolume, **_: Any) -> SegyVolume:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            gather: NMO-corrected CMP gather to stack.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        raise NotImplementedError(
            "StackProcessor: not implemented yet (summing the NMO-corrected traces of a CMP gather, "
            "which a SegyVolume reference does not carry); no synthetic result is produced"
        )
