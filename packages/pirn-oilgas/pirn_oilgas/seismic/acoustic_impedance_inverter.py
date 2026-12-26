"""``AcousticImpedanceInverter`` — model-based seismic inversion to compute acoustic impedance.

Not implemented yet. This knot will: invert seismic amplitudes to acoustic impedance with a
model-based, regularised least-squares inversion. ``process()`` validates its inputs and then
raises ``NotImplementedError``; no synthetic result is produced.

References:
    - Hampson, D.P., Schuelke, J.S. & Quirein, J.A. (2001). Use of
      multiattribute transforms to predict log properties from seismic data.
      *Geophysics*, 66(1), 220-236.
    - Russell, B.H. & Hampson, D.P. (1991). Comparison of post-stack seismic
      inversion methods. SEG Technical Program Expanded Abstracts,
      876-878. SEG-1991-0876.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class AcousticImpedanceInverter(Knot):
    """Perform model-based inversion to estimate acoustic impedance from seismic amplitudes; not implemented yet, raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        seismic_volume: Knot,
        wavelet: Knot,
        low_frequency_model: Knot,
        regularization: Knot | float = 0.0,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            seismic_volume=seismic_volume,
            wavelet=wavelet,
            low_frequency_model=low_frequency_model,
            regularization=regularization,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        seismic_volume: dict[str, Any],
        wavelet: dict[str, Any],
        low_frequency_model: dict[str, Any],
        regularization: float = 0.0,
        **_: Any,
    ) -> dict[str, Any]:
        """Validate the inputs, then raise ``NotImplementedError`` (not implemented yet).

        Args:
            seismic_volume: Dict representing the seismic amplitude volume.
            wavelet: Dict representing the extraction wavelet.
            low_frequency_model: Dict representing the low-frequency background model.
            regularization: Non-negative Tikhonov regularization weight (default 0.0).

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If an input has the wrong type.
            ValueError: If an input value is out of range.
            NotImplementedError: Always, once inputs validate; no synthetic result is produced.
        """
        if not isinstance(regularization, (int, float)):
            raise TypeError("AcousticImpedanceInverter: regularization must be numeric")
        if regularization < 0.0:
            raise ValueError("AcousticImpedanceInverter: regularization must be >= 0.0")
        for name, obj in (
            ("seismic_volume", seismic_volume),
            ("wavelet", wavelet),
            ("low_frequency_model", low_frequency_model),
        ):
            if not isinstance(obj, dict):
                raise TypeError(f"AcousticImpedanceInverter: {name} must be a dict")
        raise NotImplementedError(
            "AcousticImpedanceInverter: not implemented yet (model-based inversion that iterates to a"
            " minimum-misfit impedance, i.e. wavelet convolution with Tikhonov regularization); "
            "no synthetic result is produced"
        )
