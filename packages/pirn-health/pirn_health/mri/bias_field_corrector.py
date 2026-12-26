"""``BiasFieldCorrector`` — N4 bias-field correction.

Runs SimpleITK's ``N4BiasFieldCorrectionImageFilter`` on the image (read as
float32) and writes the corrected image to ``output_nifti_path``. Requires
SimpleITK (``mri`` extra).

Algorithm:
    1. Receive nifti_path and output_nifti_path strings.
    2. Validate that both are non-empty strings.
    3. Run N4 bias-field correction on the image.
    4. Write the corrected image and return its path.

Math:
    N4 multiplicative field model:

    $$y = x \\cdot f + n$$

    where $y$ is the observed signal, $x$ the true signal, $f$ the bias field, $n$ noise.

References:
    - Tustison et al. (2010) N4ITK: Improved N3 Bias Correction.
    - SimpleITK: https://simpleitk.readthedocs.io/
"""

from __future__ import annotations

import asyncio
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.optional_dependency import OptionalDependency


class BiasFieldCorrector(Knot):
    """Apply N4 bias-field correction to an MRI NIfTI file."""

    def __init__(
        self,
        *,
        nifti_path: Knot | str,
        output_nifti_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            nifti_path=nifti_path,
            output_nifti_path=output_nifti_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        nifti_path: str,
        output_nifti_path: str,
        **_: Any,
    ) -> str:
        """Apply N4 bias-field correction to the NIfTI volume and return the corrected output path.

        Args:
            nifti_path: Non-empty path to the input NIfTI file.
            output_nifti_path: Non-empty path for the corrected NIfTI output.

        Returns:
            Path string for the bias-field-corrected NIfTI output file.

        Raises:
            ValueError: If either argument is empty or not a non-empty string.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("output_nifti_path", output_nifti_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"BiasFieldCorrector: {label} must be a non-empty string")
        await asyncio.to_thread(self._apply_n4, nifti_path, output_nifti_path)
        return output_nifti_path

    @staticmethod
    def _apply_n4(nifti_path: str, output_nifti_path: str) -> None:
        sitk = OptionalDependency.require("SimpleITK", extra="mri", package="pirn-health")
        img = sitk.ReadImage(nifti_path, sitk.sitkFloat32)
        corrector = sitk.N4BiasFieldCorrectionImageFilter()
        corrected = corrector.Execute(img)
        sitk.WriteImage(corrected, output_nifti_path)
