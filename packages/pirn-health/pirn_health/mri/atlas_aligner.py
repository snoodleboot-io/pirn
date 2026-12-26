"""``AtlasAligner`` — align an MRI to an anatomical atlas.

Not implemented yet. It will register the image to the named atlas (MNI152 /
Talairach) with ANTs and return the path of the aligned image actually
written. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - ANTs: https://github.com/ANTsX/ANTs
    - Avants et al. (2011) A reproducible evaluation of ANTs similarity metric performance in brain image registration.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class AtlasAligner(Knot):
    """Align an MRI volume to a named atlas. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        nifti_path: Knot | str,
        atlas_name: Knot | str,
        output_aligned_path: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            nifti_path=nifti_path,
            atlas_name=atlas_name,
            output_aligned_path=output_aligned_path,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        nifti_path: str,
        atlas_name: str,
        output_aligned_path: str,
        **_: Any,
    ) -> str:
        """Align the NIfTI volume to the configured anatomical atlas and return the output aligned path.

        Args:
            nifti_path: Non-empty path to the input NIfTI file.
            atlas_name: Non-empty atlas identifier string (e.g. MNI152).
            output_aligned_path: Non-empty path for the aligned NIfTI output.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            ValueError: If any argument is empty or not a non-empty string.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        for label, value in (
            ("nifti_path", nifti_path),
            ("atlas_name", atlas_name),
            ("output_aligned_path", output_aligned_path),
        ):
            if not isinstance(value, str) or not value:
                raise ValueError(f"AtlasAligner: {label} must be a non-empty string")
        raise NotImplementedError(
            "AtlasAligner: real implementation needs ANTs registration against the named atlas "
            "and returning the aligned image actually written; no synthetic result is produced"
        )
