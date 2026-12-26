"""``IntensityNormalizer`` — z-score intensity normaliser.

Z-score normalises a NIfTI volume using the mean and standard deviation of
the whole volume and writes it to ``output_nifti_path``. Only
``method='zscore'`` is implemented; ``whitestripe`` and ``fcm`` raise
``NotImplementedError``. Requires nibabel (``mri`` extra).

Algorithm:
    1. Receive nifti_path, method, and output_nifti_path strings.
    2. Validate all are non-empty strings and method is one of zscore/whitestripe/fcm.
    3. Raise NotImplementedError for whitestripe and fcm.
    4. Compute the whole-volume mean and standard deviation (a constant volume raises ValueError).
    5. Write the z-scored volume to output_nifti_path and return the path.

Math:
    Z-score normalisation:

    $$\\tilde{v}_i = \\frac{v_i - \\mu_{\\text{volume}}}{\\sigma_{\\text{volume}}}$$

References:
    - Shinohara et al. (2014) Statistical normalization techniques for MRI.
    - intensity-normalization: https://github.com/jcreinhold/intensity-normalization
"""

from __future__ import annotations

import asyncio
from typing import Any

import numpy as np
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.optional_dependency import OptionalDependency


class IntensityNormalizer(Knot):
    """Normalise MRI intensities to a common scale."""

    def __init__(
        self,
        *,
        nifti_path: Knot | str,
        method: Knot | str,
        output_nifti_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            nifti_path=nifti_path,
            method=method,
            output_nifti_path=output_nifti_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        nifti_path: str,
        method: str,
        output_nifti_path: str,
        **_: Any,
    ) -> str:
        """Normalise MRI intensities using the configured method and return the output NIfTI path.

        Args:
            nifti_path: Non-empty path to the input NIfTI file.
            method: One of zscore, whitestripe, fcm.
            output_nifti_path: Non-empty path for the normalised NIfTI output.

        Returns:
            Path string for the intensity-normalised NIfTI output file.

        Raises:
            ValueError: If any argument is empty, method is invalid, or the volume is constant.
            NotImplementedError: If method is ``whitestripe`` or ``fcm``.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("method", method),
            ("output_nifti_path", output_nifti_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"IntensityNormalizer: {label} must be a non-empty string")
        if method not in ("zscore", "whitestripe", "fcm"):
            raise ValueError("IntensityNormalizer: method must be one of zscore/whitestripe/fcm")
        if method != "zscore":
            raise NotImplementedError(
                f"IntensityNormalizer: method {method!r} is not implemented (real implementation "
                "needs the 'intensity-normalization' package for whitestripe and fcm); "
                "only 'zscore' is available and no other method's result is substituted"
            )
        await asyncio.to_thread(self._normalize, nifti_path, output_nifti_path)
        return output_nifti_path

    @staticmethod
    def _normalize(nifti_path: str, output_nifti_path: str) -> None:
        nib = OptionalDependency.require("nibabel", extra="mri", package="pirn-health")
        img = nib.load(nifti_path)
        data: np.ndarray = np.asarray(img.dataobj, dtype=float)
        mean = float(data.mean())
        std = float(data.std())
        if std == 0.0:
            raise ValueError("IntensityNormalizer: a constant volume cannot be z-score normalised")
        normalized: np.ndarray = (data - mean) / std
        out_img = nib.Nifti1Image(normalized, img.affine, img.header)
        nib.save(out_img, output_nifti_path)
