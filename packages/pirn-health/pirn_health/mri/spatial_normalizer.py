"""``SpatialNormalizer`` — register subject MRI to a standard atlas space.

Not implemented yet. It will register the image to the standard template
(linear or non-linear) and write the warped image and warp field.
``process()`` validates its inputs and then raises ``NotImplementedError``;
no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - MNI152: https://www.mcgill.ca/bic/software/tools-data-analysis/anatomical-mri/atlases/mni-152-lin
    - FSL FNIRT: https://fsl.fmrib.ox.ac.uk/fsl/fslwiki/FNIRT
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class SpatialNormalizer(Knot):
    """Register subject MRI to a standard atlas space (MNI152, Talairach). Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        image: Knot | dict[str, Any],
        template: Knot | str,
        registration_type: Knot | str,
        degrees_of_freedom: Knot | int,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            image=image,
            template=template,
            registration_type=registration_type,
            degrees_of_freedom=degrees_of_freedom,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        image: dict[str, Any],
        template: str,
        registration_type: str,
        degrees_of_freedom: int,
        **_: Any,
    ) -> dict[str, Any]:
        """Register the subject MRI to the configured standard space template.

        Args:
            image: Dict with ``nifti_path`` (str) and ``voxel_size_mm`` (list[float]).
            template: One of MNI152, MNI152_2mm, Talairach.
            registration_type: One of linear, nonlinear.
            degrees_of_freedom: One of 6, 9, 12.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If image is not a dict.
            ValueError: If template, registration_type, or degrees_of_freedom are invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(image, dict):
            raise TypeError("SpatialNormalizer: image must be a dict")
        valid_templates = frozenset({"MNI152", "MNI152_2mm", "Talairach"})
        valid_registration_types = frozenset({"linear", "nonlinear"})
        valid_dof = frozenset({6, 9, 12})
        if not isinstance(template, str) or template not in valid_templates:
            raise ValueError(
                f"SpatialNormalizer: template must be one of {sorted(valid_templates)}"
            )
        if (
            not isinstance(registration_type, str)
            or registration_type not in valid_registration_types
        ):
            raise ValueError(
                f"SpatialNormalizer: registration_type must be one of "
                f"{sorted(valid_registration_types)}"
            )
        if not isinstance(degrees_of_freedom, int) or degrees_of_freedom not in valid_dof:
            raise ValueError(
                f"SpatialNormalizer: degrees_of_freedom must be one of {sorted(valid_dof)}"
            )
        raise NotImplementedError(
            "SpatialNormalizer: real implementation needs FSL FLIRT/FNIRT or ANTs registration to "
            "the named template, writing the warped image and warp field; no synthetic result is "
            "produced"
        )
