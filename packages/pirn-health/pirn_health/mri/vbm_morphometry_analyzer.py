"""``VBMMorphometryAnalyzer`` — voxel-based morphometry analysis of structural MRI.

Not implemented yet. It will segment tissue, smooth the modulated map and
compute tissue volume and density. ``process()`` validates its inputs and
then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Good et al. (2001) A voxel-based morphometric study of ageing in 465 normal adult human brains.
    - SPM VBM: https://www.fil.ion.ucl.ac.uk/spm/
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class VBMMorphometryAnalyzer(Knot):
    """Voxel-based morphometry analysis of structural MRI to quantify gray matter density. Not implemented yet: raises ``NotImplementedError``."""

    _valid_tissue_types: ClassVar[frozenset[str]] = frozenset(
        {"gray_matter", "white_matter", "csf"}
    )

    def __init__(
        self,
        *,
        normalized_image: Knot | dict[str, Any],
        tissue_type: Knot | str,
        smoothing_fwhm_mm: Knot | float,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            normalized_image=normalized_image,
            tissue_type=tissue_type,
            smoothing_fwhm_mm=smoothing_fwhm_mm,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        normalized_image: dict[str, Any],
        tissue_type: str,
        smoothing_fwhm_mm: float,
        **_: Any,
    ) -> dict[str, Any]:
        """Quantify gray matter density via VBM on the normalized image.

        Args:
            normalized_image: Dict with ``nifti_path`` (str), ``voxel_size_mm`` (list[float]),
                and ``n_voxels`` (int).
            tissue_type: One of gray_matter, white_matter, csf.
            smoothing_fwhm_mm: Positive Gaussian smoothing kernel FWHM in mm.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If normalized_image is not a dict.
            ValueError: If tissue_type is invalid or smoothing_fwhm_mm is not positive.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(normalized_image, dict):
            raise TypeError("VBMMorphometryAnalyzer: normalized_image must be a dict")
        if not isinstance(tissue_type, str) or tissue_type not in self._valid_tissue_types:
            raise ValueError(
                f"VBMMorphometryAnalyzer: tissue_type must be one of "
                f"{sorted(self._valid_tissue_types)}"
            )
        if not isinstance(smoothing_fwhm_mm, int | float) or float(smoothing_fwhm_mm) <= 0:
            raise ValueError("VBMMorphometryAnalyzer: smoothing_fwhm_mm must be > 0")
        raise NotImplementedError(
            "VBMMorphometryAnalyzer: real implementation needs tissue segmentation, modulation "
            "and smoothing (SPM CAT12 or FSL-VBM); no synthetic result is produced"
        )
