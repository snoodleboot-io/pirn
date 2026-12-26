"""Tests for the pure-Python :class:`Bm25Index`."""

from __future__ import annotations

import math
import random
import unittest

from pirn_agents.retrieval.bm25_index import Bm25Index
from tests.retrieval.full_scan_bm25_reference import FullScanBm25Reference


class TestBm25Index(unittest.TestCase):
    def _corpus(self) -> Bm25Index:
        index = Bm25Index()
        index.add("d1", "the quick brown fox jumps")
        index.add("d2", "a lazy brown dog sleeps")
        index.add("d3", "quantum entanglement in physics")
        return index

    def test_rejects_bad_parameters(self) -> None:
        with self.assertRaises(ValueError):
            Bm25Index(k1=-1.0)
        with self.assertRaises(ValueError):
            Bm25Index(b=1.5)

    def test_empty_index_returns_empty(self) -> None:
        assert Bm25Index().search("anything") == []

    def test_ranks_keyword_document_first(self) -> None:
        index = self._corpus()
        results = index.search("quantum physics")
        assert results
        assert results[0][0] == "d3"

    def test_shared_term_ranks_both_but_orders_by_relevance(self) -> None:
        index = self._corpus()
        results = dict(index.search("brown fox"))
        # both d1 and d2 contain "brown"; only d1 contains "fox"
        assert "d1" in results and "d2" in results
        assert results["d1"] > results["d2"]

    def test_non_matching_query_scores_nothing(self) -> None:
        index = self._corpus()
        assert index.search("unrelated vocabulary") == []

    def test_top_k_limits_results(self) -> None:
        index = self._corpus()
        assert len(index.search("brown", top_k=1)) == 1

    def test_rejects_non_positive_top_k(self) -> None:
        with self.assertRaises(ValueError):
            self._corpus().search("brown", top_k=0)

    def test_readding_replaces_document(self) -> None:
        index = Bm25Index()
        index.add("d1", "brown fox")
        index.add("d1", "grey wolf")
        assert index.search("fox") == []
        assert index.search("wolf")[0][0] == "d1"


if __name__ == "__main__":
    unittest.main()


class TestBm25IndexMatchesFullScan(unittest.TestCase):
    """Postings-based scoring must equal the old per-document scan exactly."""

    def test_randomised_corpora_score_and_order_identically(self) -> None:
        rng = random.Random(904)
        words = [f"w{i}" for i in range(25)]
        for trial in range(40):
            k1, b = rng.choice([(1.5, 0.75), (1.2, 0.0), (2.0, 1.0)])
            new, old = Bm25Index(k1=k1, b=b), FullScanBm25Reference(k1=k1, b=b)
            for step in range(rng.randint(1, 60)):
                doc_id = f"d{rng.randint(0, 40)}"  # collisions re-add (replace) a document
                text = " ".join(rng.choices(words, k=rng.randint(0, 15)))
                new.add(doc_id, text)
                old.add(doc_id, text)
                if step % 7 == 0:
                    query = " ".join(rng.choices([*words, "absent"], k=rng.randint(0, 5)))
                    top_k = rng.choice([1, 3, 10, 100])
                    got, want = new.search(query, top_k=top_k), old.search(query, top_k=top_k)
                    assert [pair[0] for pair in got] == [pair[0] for pair in want], (trial, step)
                    for (_, got_score), (_, want_score) in zip(got, want, strict=True):
                        assert math.isclose(got_score, want_score, rel_tol=1e-12)

    def test_search_visits_only_documents_that_contain_a_query_term(self) -> None:
        index = Bm25Index()
        for i in range(500):
            index.add(f"d{i}", f"filler{i} common")
        index.add("target", "needle common")
        touched: list[str] = []
        original = index._doc_len

        class Spy(dict[str, int]):
            def __getitem__(self, key: str) -> int:
                touched.append(key)
                return super().__getitem__(key)

        index._doc_len = Spy(original)
        assert index.search("needle", top_k=3)[0][0] == "target"
        assert touched == ["target"]
