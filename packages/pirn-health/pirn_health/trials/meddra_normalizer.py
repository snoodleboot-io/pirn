"""``MedDRANormalizer`` — map verbatim adverse-event terms to MedDRA PTs.

Maps each record's first observation code (the verbatim adverse-event term)
to a MedDRA preferred term using a caller-supplied ``verbatim ->
preferred_term`` mapping. A term absent from the mapping gets ``meddra_pt``
of ``None``; the verbatim string is never passed off as a preferred term. It
does not query a MedDRA dictionary or walk the SOC/HLGT/HLT/PT/LLT
hierarchy.

Algorithm:
    1. Validate term_to_pt mapping.
    2. For each record, look up the first observation code in the term map.
    3. Return annotated rows with the resolved meddra_pt field (None when unmapped).

References:
    - MedDRA MSSO. (2023). MedDRA Introductory Guide v26.0.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.clinical_trial_record import ClinicalTrialRecord


class MedDRANormalizer(Knot):
    """Annotate trial records with MedDRA preferred-term lookups."""

    def __init__(
        self,
        *,
        records: Knot | Sequence[ClinicalTrialRecord],
        term_to_pt: Knot | Mapping[str, str],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(records=records, term_to_pt=term_to_pt, _config=_config, **kwargs)

    async def process(
        self,
        records: Sequence[ClinicalTrialRecord],
        term_to_pt: Mapping[str, str],
        **_: Any,
    ) -> tuple[Mapping[str, Any], ...]:
        """Look up each record's first observation code in the term map.

        Args:
            records: Sequence of ClinicalTrialRecord objects to annotate.
            term_to_pt: Non-empty mapping of verbatim term to MedDRA preferred term.

        Returns:
            Tuple of dicts carrying trial_id, subject_id, visit_number,
            observation_codes, observed_at, and the resolved meddra_pt term (``None`` when the verbatim term is unmapped).

        Raises:
            TypeError: If term_to_pt is not a Mapping.
            ValueError: If term_to_pt is empty or has invalid keys/values.
        """
        if not isinstance(term_to_pt, Mapping):
            raise TypeError("MedDRANormalizer: term_to_pt must be a Mapping")
        if len(term_to_pt) == 0:
            raise ValueError("MedDRANormalizer: term_to_pt must be a non-empty mapping")
        for verbatim, preferred in term_to_pt.items():
            if not isinstance(verbatim, str) or not verbatim:
                raise ValueError("MedDRANormalizer: term_to_pt keys must be non-empty strings")
            if not isinstance(preferred, str) or not preferred:
                raise ValueError("MedDRANormalizer: term_to_pt values must be non-empty strings")
        annotated: list[Mapping[str, Any]] = []
        for record in records:
            verbatim = record.observation_codes[0] if record.observation_codes else ""
            preferred = term_to_pt.get(verbatim)
            annotated.append(
                {
                    "trial_id": record.trial_id,
                    "subject_id": record.subject_id,
                    "visit_number": record.visit_number,
                    "observation_codes": tuple(record.observation_codes),
                    "observed_at": record.observed_at,
                    "meddra_pt": preferred,
                }
            )
        return tuple(annotated)
