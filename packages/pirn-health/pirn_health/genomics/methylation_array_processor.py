"""``MethylationArrayProcessor`` — process Illumina methylation array data.

Not implemented yet. It will read the IDAT intensities, apply the chosen
normalisation (ssNoob / quantile / noob / raw) and compute beta values, M
values and detection p-values per probe. ``process()`` validates its inputs
and then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Aryee et al. (2014) Minfi: a flexible and comprehensive Bioconductor package for the analysis of Infinium DNA methylation microarrays.
    - ENCODE methylation pipeline: https://www.encodeproject.org/
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class MethylationArrayProcessor(Knot):
    """Process Illumina methylation array data: normalize, QC, compute beta/M values. Not implemented yet: raises ``NotImplementedError``."""

    _valid_array_types: ClassVar[frozenset[str]] = frozenset({"epic", "450k", "27k"})
    _valid_normalizations: ClassVar[frozenset[str]] = frozenset(
        {"ssnoob", "quantile", "noob", "raw"}
    )

    def __init__(
        self,
        *,
        idat_data: Knot | dict[str, Any],
        array_type: Knot | str,
        normalization: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            idat_data=idat_data,
            array_type=array_type,
            normalization=normalization,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        idat_data: dict[str, Any],
        array_type: str,
        normalization: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Normalize and QC methylation array data and return beta/M values.

        Args:
            idat_data: Dict with ``red_channel`` (list), ``green_channel`` (list),
                and ``sample_id`` (str).
            array_type: One of epic, 450k, 27k.
            normalization: One of ssnoob, quantile, noob, raw.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If idat_data is not a dict.
            ValueError: If array_type or normalization is invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(idat_data, dict):
            raise TypeError("MethylationArrayProcessor: idat_data must be a dict")
        if not isinstance(array_type, str) or array_type not in self._valid_array_types:
            raise ValueError(
                f"MethylationArrayProcessor: array_type must be one of "
                f"{sorted(self._valid_array_types)}"
            )
        if not isinstance(normalization, str) or normalization not in self._valid_normalizations:
            raise ValueError(
                f"MethylationArrayProcessor: normalization must be one of "
                f"{sorted(self._valid_normalizations)}"
            )
        raise NotImplementedError(
            "MethylationArrayProcessor: real implementation needs IDAT parsing and probe "
            "annotation with minfi-style normalisation and detection p-values (for example minfi "
            "or pyIDAT); no synthetic result is produced"
        )
