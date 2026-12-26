"""``WhiteMatterAnalyzer`` — white-matter integrity / FA / MD analysis.

Not implemented yet. It will fit a diffusion tensor and report mean FA and
MD inside each named white-matter tract. ``process()`` validates its inputs
and then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Basser et al. (1994) MR diffusion tensor spectroscopy and imaging.
    - dipy: https://dipy.org/
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class WhiteMatterAnalyzer(Knot):
    """Compute per-tract DTI metrics from a DWI volume. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        dwi_nifti_path: Knot | str,
        bvec_path: Knot | str,
        bval_path: Knot | str,
        tracts: Knot | Sequence[str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            dwi_nifti_path=dwi_nifti_path,
            bvec_path=bvec_path,
            bval_path=bval_path,
            tracts=tracts,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        dwi_nifti_path: str,
        bvec_path: str,
        bval_path: str,
        tracts: Sequence[str],
        **_: Any,
    ) -> Mapping[str, Mapping[str, float]]:
        """Compute FA and MD metrics per tract from the DWI volume and return a tract-to-metrics mapping.

        Args:
            dwi_nifti_path: Non-empty path to the DWI NIfTI file.
            bvec_path: Non-empty path to the b-vector file.
            bval_path: Non-empty path to the b-value file.
            tracts: List or tuple of tract name strings to analyse.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any path is empty.
            TypeError: If tracts is not list/tuple or contains non-strings.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("dwi_nifti_path", dwi_nifti_path),
            ("bvec_path", bvec_path),
            ("bval_path", bval_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"WhiteMatterAnalyzer: {label} must be a non-empty string")
        if not isinstance(tracts, (list, tuple)):
            raise TypeError("WhiteMatterAnalyzer: tracts must be list/tuple")
        for tract in tracts:
            if not isinstance(tract, str):
                raise TypeError("WhiteMatterAnalyzer: every tract must be a string")
        raise NotImplementedError(
            "WhiteMatterAnalyzer: real implementation needs DTI fitting (dipy) plus a tract atlas "
            "to compute per-tract FA/MD; no synthetic result is produced"
        )
