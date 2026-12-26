"""``NearDuplicateGrouper`` — cluster near-duplicate records by token overlap.

Consolidation's first step: partition a batch of
:class:`~pirn_agents.memory.management.memory_record.MemoryRecord` into groups of
near-duplicates so each group can collapse to one semantic fact. Similarity is
provider-neutral and pure-python — the Jaccard overlap of case-folded word-token
*sets* — so no embedder or backend is required on the consolidation path:

.. math::

    J(a, b) = \\frac{|T(a) \\cap T(b)|}{|T(a) \\cup T(b)|}

Two records join the same group when ``J`` meets ``threshold``. Grouping is
transitive via union-find: ``a~b`` and ``b~c`` place all three together even if
``a`` and ``c`` alone fall below threshold. Input order is preserved — a group's
records keep their original relative order, and groups are returned ordered by
their earliest member — so consolidation is deterministic.
"""

from __future__ import annotations

import math
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, ClassVar

from pirn.core.pirn_opaque_value import PirnOpaqueValue

from pirn_agents.memory.management.memory_record import MemoryRecord


@dataclass(frozen=True)
class NearDuplicateGrouper(PirnOpaqueValue):
    """Groups records whose token-set Jaccard similarity meets ``threshold``.

    Attributes
    ----------
    threshold:
        Minimum Jaccard overlap in ``(0, 1]`` for two records to be linked.
        This frozen field is the one declaration of the consolidation
        similarity floor — no caller re-states the number.
    """

    #: Word-token pattern (Rule: no module-level constants). ``ClassVar``
    #: excludes it from the dataclass's own fields.
    _token: ClassVar[re.Pattern[str]] = re.compile(r"[a-z0-9]+")

    threshold: float = 0.6

    def __post_init__(self) -> None:
        if not isinstance(self.threshold, (int, float)) or isinstance(self.threshold, bool):
            raise TypeError("NearDuplicateGrouper: threshold must be a real number")
        if not 0.0 < float(self.threshold) <= 1.0:
            raise ValueError(
                f"NearDuplicateGrouper: threshold must be in (0, 1], got {self.threshold!r}"
            )

    def group(self, records: Sequence[MemoryRecord]) -> list[list[MemoryRecord]]:
        """Partition ``records`` into near-duplicate groups.

        Args:
            records: The records to cluster.

        Returns:
            A list of groups; each group is a list of records in original order,
            and groups are ordered by their earliest member.

        Raises:
            TypeError: If any element is not a :class:`MemoryRecord`.
        """
        items = tuple(records)
        for index, record in enumerate(items):
            if not isinstance(record, MemoryRecord):
                raise TypeError(
                    f"NearDuplicateGrouper: records[{index}] must be a MemoryRecord, "
                    f"got {type(record).__name__}"
                )
        token_sets = [self._tokenize(record.data.content) for record in items]
        parent = list(range(len(items)))
        self._link_similar(token_sets, parent)
        groups: dict[int, list[MemoryRecord]] = {}
        for index, record in enumerate(items):
            groups.setdefault(self._find(parent, index), []).append(record)
        return [groups[root] for root in sorted(groups)]

    def _link_similar(self, token_sets: Sequence[frozenset[str]], parent: list[int]) -> None:
        """Union every pair whose Jaccard similarity meets ``threshold``.

        Finds exactly the pairs the all-pairs scan would, without scoring them
        all. Two exact filters bound the candidates:

        * **size bound** -- ``J(a, b) <= min(|a|, |b|) / max(|a|, |b|)``, so a
          pair whose size ratio is already below ``threshold`` cannot match;
        * **prefix filter** -- with every set's tokens ordered rarest-first, a
          pair with ``J >= t`` must share a token inside both sets' first
          ``|x| - ceil(t * |x|) + 1`` tokens, so only those tokens are indexed.

        Survivors are scored with :meth:`_jaccard`, so the edge set (and hence
        the connected components) is identical to the all-pairs result. Two
        empty sets have ``J == 1.0`` and are linked directly.
        """
        frequency: dict[str, int] = {}
        for tokens in token_sets:
            for token in tokens:
                frequency[token] = frequency.get(token, 0) + 1
        rank = {
            token: position
            for position, token in enumerate(sorted(frequency, key=frequency.__getitem__))
        }
        index: dict[str, list[int]] = {}
        first_empty: int | None = None
        for current, tokens in enumerate(token_sets):
            if not tokens:
                if first_empty is None:
                    first_empty = current
                else:
                    self._union(parent, first_empty, current)
                continue
            size = len(tokens)
            needed = max(1, math.ceil(self.threshold * size - 1e-9))
            prefix = sorted(tokens, key=rank.__getitem__)[: size - needed + 1]
            candidates: set[int] = set()
            for token in prefix:
                candidates.update(index.get(token, ()))
                index.setdefault(token, []).append(current)
            for other in sorted(candidates):
                if self._find(parent, other) == self._find(parent, current):
                    continue
                other_size = len(token_sets[other])
                if min(size, other_size) / max(size, other_size) < self.threshold:
                    continue
                if self._jaccard(token_sets[other], tokens) >= self.threshold:
                    self._union(parent, other, current)

    def _pirn_audit_dict(self) -> dict[str, Any]:
        return {"threshold": self.threshold}

    @classmethod
    def _tokenize(cls, text: str) -> frozenset[str]:
        """Return the case-folded word-token set of ``text``."""
        return frozenset(cls._token.findall(text.lower()))

    @staticmethod
    def _jaccard(left: frozenset[str], right: frozenset[str]) -> float:
        """Return the Jaccard similarity of two token sets (``0.0`` when both empty)."""
        if not left and not right:
            return 1.0
        union = left | right
        if not union:
            return 0.0
        return len(left & right) / len(union)

    @staticmethod
    def _find(parent: list[int], node: int) -> int:
        """Return the union-find root of ``node``, compressing the path."""
        root = node
        while parent[root] != root:
            root = parent[root]
        while parent[node] != root:
            parent[node], node = root, parent[node]
        return root

    def _union(self, parent: list[int], left: int, right: int) -> None:
        """Merge the sets containing ``left`` and ``right``, favouring the lower root."""
        left_root = self._find(parent, left)
        right_root = self._find(parent, right)
        if left_root == right_root:
            return
        low, high = sorted((left_root, right_root))
        parent[high] = low
