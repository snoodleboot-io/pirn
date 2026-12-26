"""``ReadmissionRiskScorer`` — per-patient readmission-risk model.

Not implemented yet. It will score readmission risk with a trained
classifier loaded from a model registry. ``process()`` validates its inputs
and then raises ``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - LACE Index: https://www.ncbi.nlm.nih.gov/pmc/articles/PMC2845681/
    - HL7 FHIR R4 RiskAssessment: https://hl7.org/fhir/R4/riskassessment.html
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.clinical_record import ClinicalRecord


class ReadmissionRiskScorer(Knot):
    """Emit a readmission-risk score in [0, 1] per patient. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        records: Knot | Sequence[ClinicalRecord],
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(records=records, _config=_config, **kwargs)

    async def process(
        self,
        records: Sequence[ClinicalRecord],
        **_: Any,
    ) -> Mapping[str, float]:
        """Score each patient's readmission risk from observation code count and return a patient_id-to-score map.

        Args:
            records: Sequence of ClinicalRecords to score.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If records is not a list/tuple or contains non-ClinicalRecord items.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(records, (list, tuple)):
            raise TypeError("ReadmissionRiskScorer: records must be a list or tuple")
        for record in records:
            if not isinstance(record, ClinicalRecord):
                raise TypeError("ReadmissionRiskScorer: every record must be a ClinicalRecord")
        raise NotImplementedError(
            "ReadmissionRiskScorer: real implementation needs a trained readmission-risk model "
            "(for example scikit-learn or XGBoost); no synthetic result is produced"
        )
