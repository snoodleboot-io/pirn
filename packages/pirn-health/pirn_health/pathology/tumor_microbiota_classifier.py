"""``TumorMicrobiotaClassifier`` — classify tumor microbiota from sequencing data.

Not implemented yet. It will classify microbial reads against a reference
database at the requested taxonomic level. ``process()`` validates its
inputs and then raises ``NotImplementedError``; no synthetic result is
produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - Poore, G.D., et al. (2020). Microbiome analyses of blood and tissues suggest cancer diagnostic approach. Nature.
"""

from __future__ import annotations

from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig


class TumorMicrobiotaClassifier(Knot):
    """Classify tumor microbiota from 16S rRNA sequencing or metagenomic data. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        sequence_data: Knot | dict[str, Any],
        classifier_model: Knot | str,
        confidence_threshold: Knot | float,
        taxonomic_level: Knot | str,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(
            sequence_data=sequence_data,
            classifier_model=classifier_model,
            confidence_threshold=confidence_threshold,
            taxonomic_level=taxonomic_level,
            _config=_config,
            **kwargs,
        )

    async def process(
        self,
        sequence_data: dict[str, Any],
        classifier_model: str,
        confidence_threshold: float,
        taxonomic_level: str,
        **_: Any,
    ) -> dict[str, Any]:
        """Classify microbiota taxa from sequencing reads.

        Args:
            sequence_data: Dict with reads (list of read strings) and sample_id (str).
            classifier_model: Name of the classifier model to use.
            confidence_threshold: Minimum classification confidence in [0.0, 1.0].
            taxonomic_level: One of 'phylum', 'class', 'order', 'family', 'genus', 'species'.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If sequence_data is not a dict.
            ValueError: If classifier_model is empty, confidence_threshold is out of range,
                or taxonomic_level is invalid.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(sequence_data, dict):
            raise TypeError("TumorMicrobiotaClassifier: sequence_data must be a dict")
        if not isinstance(classifier_model, str) or not classifier_model:
            raise ValueError(
                "TumorMicrobiotaClassifier: classifier_model must be a non-empty string"
            )
        if not isinstance(confidence_threshold, (int, float)) or not (
            0.0 <= float(confidence_threshold) <= 1.0
        ):
            raise ValueError(
                "TumorMicrobiotaClassifier: confidence_threshold must be in [0.0, 1.0]"
            )
        valid_taxonomic_levels = frozenset(
            {"phylum", "class", "order", "family", "genus", "species"}
        )
        if taxonomic_level not in valid_taxonomic_levels:
            raise ValueError(
                "TumorMicrobiotaClassifier: taxonomic_level must be one of "
                "'phylum', 'class', 'order', 'family', 'genus', 'species'"
            )
        raise NotImplementedError(
            "TumorMicrobiotaClassifier: real implementation needs a taxonomic read classifier "
            "(for example Kraken2 or Centrifuge) and a reference database; no synthetic result is "
            "produced"
        )
