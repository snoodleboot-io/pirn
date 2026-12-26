"""``DTIPreprocessor`` — preprocess diffusion tensor imaging data.

Not implemented yet. It will denoise (MP-PCA) and eddy-correct the diffusion
data and write the preprocessed DWI file. ``process()`` validates its inputs
and then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Veraart et al. (2016) Denoising of diffusion MRI using random matrix theory.
    - Andersson & Sotiropoulos (2016) An integrated approach to correction for off-resonance effects and subject movement in diffusion MR imaging.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class DTIPreprocessor(Knot):
    """Preprocess DTI data: denoise, eddy correction, brain extraction. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        dwi_data: Knot | dict[str, Any],
        bvec_file: Knot | dict[str, Any],
        bval_file: Knot | dict[str, Any],
        eddy_correct: Knot | bool = True,
        denoise: Knot | bool = True,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            dwi_data=dwi_data,
            bvec_file=bvec_file,
            bval_file=bval_file,
            eddy_correct=eddy_correct,
            denoise=denoise,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        dwi_data: dict[str, Any],
        bvec_file: dict[str, Any],
        bval_file: dict[str, Any],
        eddy_correct: bool = True,
        denoise: bool = True,
        **_: Any,
    ) -> dict[str, Any]:
        """Denoise, apply eddy correction, and extract brain from DWI data.

        Args:
            dwi_data: Dict with DWI volume data.
            bvec_file: Dict with b-vector data.
            bval_file: Dict with b-value data.
            eddy_correct: Whether to apply eddy current correction.
            denoise: Whether to apply MP-PCA denoising.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If any data argument is not a dict or flags are not bools.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(dwi_data, dict):
            raise TypeError("DTIPreprocessor: dwi_data must be a dict")
        if not isinstance(bvec_file, dict):
            raise TypeError("DTIPreprocessor: bvec_file must be a dict")
        if not isinstance(bval_file, dict):
            raise TypeError("DTIPreprocessor: bval_file must be a dict")
        if not isinstance(eddy_correct, bool):
            raise TypeError("DTIPreprocessor: eddy_correct must be a bool")
        if not isinstance(denoise, bool):
            raise TypeError("DTIPreprocessor: denoise must be a bool")

        raise NotImplementedError(
            "DTIPreprocessor: real implementation needs MP-PCA denoising and eddy/motion "
            "correction (dipy or FSL eddy) writing the preprocessed DWI; no synthetic result is "
            "produced"
        )
