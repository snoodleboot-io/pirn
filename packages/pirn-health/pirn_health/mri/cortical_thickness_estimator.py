"""``CorticalThicknessEstimator`` — estimate per-region cortical thickness.

Not implemented yet. It will estimate per-region cortical thickness
(FreeSurfer ``recon-all`` stats or ANTs DiReCT). ``process()`` validates its
inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Fischl & Dale (2000) Measuring the thickness of the human cerebral cortex from magnetic resonance images.
    - FreeSurfer: https://surfer.nmr.mgh.harvard.edu/
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class CorticalThicknessEstimator(Knot):
    """Estimate cortical thickness per region from a T1w MRI. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        t1_nifti_path: Knot | str,
        regions: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            t1_nifti_path=t1_nifti_path,
            regions=regions,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        t1_nifti_path: str,
        regions: Sequence[str],
        **_: Any,
    ) -> Mapping[str, float]:
        """Estimate cortical thickness for each configured region and return a region-to-thickness-mm mapping.

        Args:
            t1_nifti_path: Non-empty path to the T1-weighted NIfTI file.
            regions: List or tuple of region name strings to estimate.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If t1_nifti_path is empty.
            TypeError: If regions is not list/tuple or contains non-strings.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(t1_nifti_path, str) or not t1_nifti_path:
            raise ValueError("CorticalThicknessEstimator: t1_nifti_path must be non-empty")
        if not isinstance(regions, (list, tuple)):
            raise TypeError("CorticalThicknessEstimator: regions must be list/tuple")
        for region in regions:
            if not isinstance(region, str):
                raise TypeError("CorticalThicknessEstimator: every region must be a string")
        raise NotImplementedError(
            "CorticalThicknessEstimator: real implementation needs FreeSurfer recon-all with "
            "parsing of its per-region thickness stats, or ANTs DiReCT; no synthetic result is "
            "produced"
        )
