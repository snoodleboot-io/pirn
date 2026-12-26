"""``OMOPCDMMapper`` — map a :class:`ClinicalRecord` to OMOP CDM rows.

Not implemented yet. It will resolve source codes against the OMOP
vocabulary tables (``concept``, ``concept_relationship``) and emit one row
per OMOP target table. ``process()`` validates its inputs and then raises
``NotImplementedError``; no synthetic result is produced.

Raises:
    NotImplementedError: Always, once the inputs validate.

References:
    - OMOP CDM: https://ohdsi.github.io/CommonDataModel/
    - OHDSI: https://www.ohdsi.org/
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig

from pirn_health.types.clinical_record import ClinicalRecord


class OMOPCDMMapper(Knot):
    """Map a :class:`ClinicalRecord` to an OMOP CDM row tuple. Not implemented yet: raises ``NotImplementedError``."""

    def __init__(
        self,
        *,
        record: Knot | ClinicalRecord,
        _config: KnotConfig,
        **kwargs: Any,
    ) -> None:
        super().__init__(record=record, _config=_config, **kwargs)

    async def process(
        self,
        record: ClinicalRecord,
        **_: Any,
    ) -> tuple[Mapping[str, Any], ...]:
        """Map the ClinicalRecord to an OMOP observation row tuple.

        Args:
            record: The ClinicalRecord to map to OMOP CDM format.

        Returns:
            Never returns; always raises ``NotImplementedError``.

        Raises:
            TypeError: If record is not a ClinicalRecord.
            NotImplementedError: Always, once the inputs validate; no synthetic result is produced.
        """
        if not isinstance(record, ClinicalRecord):
            raise TypeError("OMOPCDMMapper: record must be a ClinicalRecord")
        raise NotImplementedError(
            "OMOPCDMMapper: real implementation needs OMOP vocabulary lookups (concept and "
            "concept_relationship tables) to resolve concept ids; no synthetic result is produced"
        )
