"""``DatasetManifest`` — a typed reference to an ML training/eval dataset.

The dataset's actual rows are not embedded in this value; the value is
a *reference* (logical name + provenance) that downstream knots resolve
when they need to materialise the data. This keeps content-addressing
cheap and avoids accidental memory bloat in lineage records.

``row_indices`` is a :class:`RowSelection` naming the source rows a partition
covers (positions into the source dataset, in partition order, packed as int64
bytes). An empty selection means the reference covers the whole source; fold and split partitions set it so
their membership — not just their size — is part of the reference. The audit
view records the selection's count and digest, never the positions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from pirn.core.pirn_opaque_value import PirnOpaqueValue

from pirn_ml.types.row_selection import RowSelection


@dataclass(frozen=True)
class DatasetManifest(PirnOpaqueValue):
    """Reference to a dataset shaped for ML consumption."""

    name: str = ""
    feature_names: tuple[str, ...] = ()
    target_name: str | None = None
    row_count: int = 0
    source_uri: str = ""
    fetched_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    row_indices: RowSelection = field(default_factory=RowSelection)

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "feature_names": list(self.feature_names),
            "target_name": self.target_name,
            "row_count": self.row_count,
            "source_uri": self.source_uri,
            "fetched_at": self.fetched_at.isoformat(),
            "row_indices": self.row_indices.identity(),
        }
