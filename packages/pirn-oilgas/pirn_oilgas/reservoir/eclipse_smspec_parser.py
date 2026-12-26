"""``EclipseSmspecParser`` — parse an Eclipse SMSPEC summary file.

Not implemented yet. This knot will: read an Eclipse summary vector's time axis from the SMSPEC
and UNSMRY files with ``resfo``. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

References:
    - Schlumberger (2014). *ECLIPSE Reservoir Simulation Software Reference
      Manual*, Section 5 — Summary File Format (SMSPEC + UNSMRY).
    - OPM Project (2023). *OPM Flow Reference Manual*, Appendix D — SMSPEC
      binary format.
    - resfo (LGPL-3): https://github.com/equinor/resfo
"""

from __future__ import annotations

import os
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_oilgas.types.scada_time_series import ScadaTimeSeries


class EclipseSmspecParser(Knot):
    """Parse an Eclipse SMSPEC binary into a :class:`ScadaTimeSeries` reference; not implemented yet, raises ``NotImplementedError``."""

    @staticmethod
    def _decode_keyword(raw_value: Any) -> str:
        return raw_value.decode() if isinstance(raw_value, (bytes, bytearray)) else str(raw_value)

    def __init__(
        self,
        *,
        smspec_path: Knot | str,
        vector_name: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            smspec_path=smspec_path,
            vector_name=vector_name,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        smspec_path: str,
        vector_name: str,
        **_: Any,
    ) -> ScadaTimeSeries:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            smspec_path: Non-empty path to the Eclipse SMSPEC binary file.
            vector_name: Non-empty Eclipse summary vector name (e.g. ``WOPR:W1``).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If an input value is out of range.
            FileNotFoundError: If the SMSPEC file does not exist.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(smspec_path, str) or not smspec_path:
            raise ValueError("EclipseSmspecParser: smspec_path must be a non-empty string")
        if not isinstance(vector_name, str) or not vector_name:
            raise ValueError("EclipseSmspecParser: vector_name must be a non-empty string")
        if not os.path.isfile(smspec_path):
            raise FileNotFoundError(f"EclipseSmspecParser: SMSPEC file not found: {smspec_path}")
        raise NotImplementedError(
            "EclipseSmspecParser: not implemented yet (reading the SMSPEC and the matching UNSMRY "
            "file with 'resfo' (pirn-oilgas[oilgas]) to recover the vector's sample count and time "
            "axis); no synthetic result is produced"
        )
