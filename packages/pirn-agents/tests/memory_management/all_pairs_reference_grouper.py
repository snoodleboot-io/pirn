"""The pre-PIR-904 all-pairs ``NearDuplicateGrouper.group``, kept as a test oracle."""

from __future__ import annotations

from collections.abc import Sequence

from pirn_agents.memory.management.memory_record import MemoryRecord
from pirn_agents.memory.management.near_duplicate_grouper import NearDuplicateGrouper


class AllPairsReferenceGrouper:
    """Scores every pair with Jaccard, exactly as the original implementation did."""

    def __init__(self, threshold: float) -> None:
        self._grouper = NearDuplicateGrouper(threshold=threshold)

    def group(self, records: Sequence[MemoryRecord]) -> list[list[MemoryRecord]]:
        grouper = self._grouper
        items = tuple(records)
        token_sets = [grouper._tokenize(record.data.content) for record in items]
        parent = list(range(len(items)))
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                if grouper._jaccard(token_sets[i], token_sets[j]) >= grouper.threshold:
                    grouper._union(parent, i, j)
        groups: dict[int, list[MemoryRecord]] = {}
        for index, record in enumerate(items):
            groups.setdefault(grouper._find(parent, index), []).append(record)
        return [groups[root] for root in sorted(groups)]
