"""``BrainAgeEstimator`` — estimate biological brain age from structural MRI features.

Not implemented yet. It will predict brain age with a trained regression
model (``model_name``) fitted on the reference population. ``process()``
validates its inputs and then raises ``NotImplementedError``; no synthetic
result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Cole et al. (2017) Predicting brain age with deep learning from raw imaging data.
    - brainageR: https://github.com/james-cole/brainageR
"""

from __future__ import annotations

from typing import Any, ClassVar

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class BrainAgeEstimator(Knot):
    """Estimate biological brain age from structural MRI features. Not implemented yet: raises ``NotImplementedError``."""

    _valid_populations: ClassVar[frozenset[str]] = frozenset({"ukbiobank", "adni", "combined"})

    def __init__(
        self,
        *,
        mri_features: Knot | dict[str, Any],
        model_name: Knot | str,
        reference_population: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            mri_features=mri_features,
            model_name=model_name,
            reference_population=reference_population,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        mri_features: dict[str, Any],
        model_name: str,
        reference_population: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Estimate brain age from structural MRI features using the configured model.

        Args:
            mri_features: Dict with ``cortical_thickness`` (dict[str, float]),
                ``subcortical_volumes`` (dict[str, float]), and ``chronological_age`` (float).
            model_name: Non-empty model identifier string.
            reference_population: One of ukbiobank, adni, combined.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If mri_features is not a dict.
            ValueError: If model_name is empty or reference_population is invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(mri_features, dict):
            raise TypeError("BrainAgeEstimator: mri_features must be a dict")
        if not isinstance(model_name, str) or not model_name:
            raise ValueError("BrainAgeEstimator: model_name must be non-empty")
        if (
            not isinstance(reference_population, str)
            or reference_population not in self._valid_populations
        ):
            raise ValueError(
                f"BrainAgeEstimator: reference_population must be one of "
                f"{sorted(self._valid_populations)}"
            )
        raise NotImplementedError(
            "BrainAgeEstimator: real implementation needs a trained brain-age regression model "
            "loaded by model_name and fitted on the reference population; no synthetic result is "
            "produced"
        )
