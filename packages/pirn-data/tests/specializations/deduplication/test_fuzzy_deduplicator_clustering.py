"""Union-find clustering and the length prefilter of :class:`FuzzyDeduplicator`."""

from __future__ import annotations

import random
import unittest
from typing import Any
from unittest.mock import patch

from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.tapestry import Tapestry

from pirn_data.specializations.deduplication.fuzzy_deduplicator import FuzzyDeduplicator


def _dedupe(rows: list[dict[str, Any]], metric: str, threshold: float, key_len: int = 1) -> Any:
    with Tapestry():
        knot = FuzzyDeduplicator(
            rows=Parameter("rows", list, _config=KnotConfig(id="rows")),
            match_column="name",
            blocking_key_length=key_len,
            similarity_metric=metric,
            threshold=threshold,
            _config=KnotConfig(id="fuzzy"),
        )
    return knot.process(
        rows=rows,
        match_column="name",
        blocking_key_length=key_len,
        similarity_metric=metric,
        threshold=threshold,
    )


class TestFuzzyDeduplicatorClustering(unittest.IsolatedAsyncioTestCase):
    async def test_transitive_chain_ends_in_one_cluster(self) -> None:
        # aaaa~aaab and aaab~aabb score 0.75; aaaa vs aabb scores 0.5.
        self.assertLess(FuzzyDeduplicator._levenshtein("aaaa", "aabb"), 0.75)
        for names in (["aaaa", "aaab", "aabb"], ["aabb", "aaab", "aaaa"], ["aaab", "aabb", "aaaa"]):
            rows = [{"name": n} for n in names]
            result = await _dedupe(rows, "levenshtein", 0.75)
            self.assertEqual(result, [rows[0]], names)

    async def test_first_row_of_each_cluster_is_kept_in_order(self) -> None:
        names = ["bob", "alice", "bobb", "alicf", "carol"]
        rows = [{"name": n} for n in names]
        result = await _dedupe(rows, "levenshtein", 0.7)
        self.assertEqual([r["name"] for r in result], ["bob", "alice", "carol"])

    async def test_pairs_already_in_one_cluster_are_not_rescored(self) -> None:
        rows = [{"name": "same"} for _ in range(12)]
        with patch.object(FuzzyDeduplicator, "_score", wraps=FuzzyDeduplicator._score) as scorer:
            result = await _dedupe(rows, "jaro_winkler", 0.9)
        self.assertEqual(result, [rows[0]])
        self.assertEqual(scorer.call_count, 11)

    async def test_length_prefilter_skips_scoring_hopeless_pairs(self) -> None:
        rows = [{"name": "a"}, {"name": "a" + "b" * 40}]
        for metric in ("levenshtein", "jaro_winkler"):
            with patch.object(
                FuzzyDeduplicator, "_score", wraps=FuzzyDeduplicator._score
            ) as scorer:
                result = await _dedupe(rows, metric, 0.9)
            self.assertEqual(result, rows)
            self.assertEqual(scorer.call_count, 0, metric)

    def test_prefilter_never_rejects_a_pair_that_would_match(self) -> None:
        rng = random.Random(11)
        for _ in range(4000):
            str_a = "".join(rng.choice("ab") for _ in range(rng.randint(1, 9)))
            str_b = "".join(rng.choice("ab") for _ in range(rng.randint(1, 9)))
            threshold = rng.choice([0.3, 0.5, 0.7, 0.8, 0.9, 1.0])
            for metric in ("levenshtein", "jaro_winkler"):
                if FuzzyDeduplicator._cannot_reach(metric, len(str_a), len(str_b), threshold):
                    score = FuzzyDeduplicator._score(metric, str_a, str_b)
                    self.assertLess(score, threshold, (metric, str_a, str_b, threshold))
