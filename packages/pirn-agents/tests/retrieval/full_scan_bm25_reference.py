"""The pre-PIR-904 full-scan ``Bm25Index``, kept as a test oracle."""

from __future__ import annotations

import math
import re
from collections import Counter


class FullScanBm25Reference:
    """Scores every document per query, recomputing idf and average length each time."""

    def __init__(self, k1: float = 1.5, b: float = 0.75) -> None:
        self._k1 = k1
        self._b = b
        self._doc_ids: list[str] = []
        self._doc_terms: dict[str, Counter[str]] = {}
        self._doc_len: dict[str, int] = {}
        self._doc_freq: Counter[str] = Counter()

    def add(self, doc_id: str, text: str) -> None:
        if doc_id in self._doc_terms:
            for term in self._doc_terms[doc_id]:
                self._doc_freq[term] -= 1
                if self._doc_freq[term] <= 0:
                    del self._doc_freq[term]
        else:
            self._doc_ids.append(doc_id)
        terms = Counter(re.findall(r"[a-z0-9]+", text.lower()))
        self._doc_terms[doc_id] = terms
        self._doc_len[doc_id] = sum(terms.values())
        for term in terms:
            self._doc_freq[term] += 1

    def search(self, query: str, top_k: int = 10) -> list[tuple[str, float]]:
        corpus_size = len(self._doc_ids)
        if corpus_size == 0:
            return []
        query_terms = re.findall(r"[a-z0-9]+", query.lower())
        avg_len = sum(self._doc_len.values()) / len(self._doc_len)
        scored: list[tuple[str, float]] = []
        for doc_id in self._doc_ids:
            terms = self._doc_terms[doc_id]
            length = self._doc_len[doc_id]
            score = 0.0
            for term in query_terms:
                freq = terms.get(term, 0)
                if freq == 0:
                    continue
                n_t = self._doc_freq.get(term, 0)
                idf = math.log(1.0 + (corpus_size - n_t + 0.5) / (n_t + 0.5))
                denom = freq + self._k1 * (1.0 - self._b + self._b * length / avg_len)
                score += idf * (freq * (self._k1 + 1.0)) / denom
            if score > 0.0:
                scored.append((doc_id, score))
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:top_k]
