"""Unit tests for :class:`NearDuplicateGrouper`."""

from __future__ import annotations

import random
import unittest

from pirn_agents.memory.management.memory_record import MemoryRecord
from pirn_agents.memory.management.near_duplicate_grouper import NearDuplicateGrouper
from tests.memory_management.all_pairs_reference_grouper import AllPairsReferenceGrouper
from tests.memory_management.conftest import make_record


class TestNearDuplicateGrouperValidation(unittest.TestCase):
    def test_rejects_out_of_range_threshold(self) -> None:
        with self.assertRaises(ValueError):
            NearDuplicateGrouper(threshold=0.0)
        with self.assertRaises(ValueError):
            NearDuplicateGrouper(threshold=1.5)

    def test_rejects_non_record(self) -> None:
        grouper = NearDuplicateGrouper()
        with self.assertRaises(TypeError):
            grouper.group(["bad"])  # pyright: ignore[reportArgumentType]  # strings instead of records: exercises the element type check


class TestNearDuplicateGrouperGrouping(unittest.TestCase):
    def test_groups_near_duplicates_together(self) -> None:
        grouper = NearDuplicateGrouper(threshold=0.5)
        records = [
            make_record(id="a", content="the cat sat on the mat"),
            make_record(id="b", content="the cat sat on a mat"),
            make_record(id="c", content="quantum physics is hard"),
        ]
        groups = grouper.group(records)
        ids = {tuple(r.data.id for r in group) for group in groups}
        assert ("a", "b") in ids
        assert ("c",) in ids

    def test_transitive_linking_merges_chain(self) -> None:
        grouper = NearDuplicateGrouper(threshold=0.5)
        records = [
            make_record(id="a", content="alpha beta gamma delta"),
            make_record(id="b", content="beta gamma delta epsilon"),
            make_record(id="c", content="gamma delta epsilon zeta"),
        ]
        groups = grouper.group(records)
        # a~b and b~c link all three even though a and c share less.
        assert len(groups) == 1
        assert [r.data.id for r in groups[0]] == ["a", "b", "c"]

    def test_distinct_content_stays_separate(self) -> None:
        grouper = NearDuplicateGrouper(threshold=0.6)
        records = [
            make_record(id="a", content="apples and oranges"),
            make_record(id="b", content="rockets to the moon"),
        ]
        groups = grouper.group(records)
        assert len(groups) == 2

    def test_empty_input_returns_empty(self) -> None:
        assert NearDuplicateGrouper().group([]) == []

    def test_groups_ordered_by_earliest_member(self) -> None:
        grouper = NearDuplicateGrouper(threshold=0.6)
        records = [
            make_record(id="a", content="unique first item"),
            make_record(id="b", content="shared shared shared token"),
            make_record(id="c", content="shared shared shared token"),
        ]
        groups = grouper.group(records)
        assert groups[0][0].data.id == "a"

    def test_audit_dict_emits_the_threshold(self) -> None:
        assert NearDuplicateGrouper()._pirn_audit_dict() == {"threshold": 0.6}


class TestNearDuplicateGrouperMatchesAllPairs(unittest.TestCase):
    """The indexed grouper must equal the all-pairs oracle on any input."""

    @staticmethod
    def _ids(groups: list[list[MemoryRecord]]) -> list[list[str]]:
        return [[record.data.id for record in group] for group in groups]

    def test_randomised_inputs_give_identical_groups_in_identical_order(self) -> None:
        rng = random.Random(904)
        vocab = [f"w{i}" for i in range(40)]
        stopwords = ["the", "a", "of"]
        for trial in range(120):
            threshold = rng.choice([0.2, 0.34, 0.5, 0.6, 2 / 3, 0.75, 0.9, 1.0])
            base = [rng.choices(vocab, k=rng.randint(0, 12)) for _ in range(6)]
            records = []
            for index in range(rng.randint(0, 60)):
                words = list(rng.choice(base))
                for _ in range(rng.randint(0, 3)):
                    words.append(rng.choice(vocab))
                if rng.random() < 0.6:
                    words.extend(stopwords)
                rng.shuffle(words)
                records.append(make_record(id=f"r{index}", content=" ".join(words)))
            expected = AllPairsReferenceGrouper(threshold).group(records)
            actual = NearDuplicateGrouper(threshold=threshold).group(records)
            assert self._ids(actual) == self._ids(expected), (trial, threshold)

    def test_empty_content_records_group_together_and_apart_from_the_rest(self) -> None:
        records = [
            make_record(id="e1", content=""),
            make_record(id="x", content="alpha beta"),
            make_record(id="e2", content="!!!"),
        ]
        groups = NearDuplicateGrouper(threshold=0.5).group(records)
        assert self._ids(groups) == [["e1", "e2"], ["x"]]

    def test_scores_far_fewer_pairs_than_all_pairs_on_distinct_records(self) -> None:
        records = [
            make_record(id=f"r{i}", content=f"common uniq{i} other{i} more{i}") for i in range(200)
        ]
        grouper = NearDuplicateGrouper(threshold=0.6)
        calls = 0
        original = grouper._jaccard

        def counting(
            left: frozenset[str], right: frozenset[str]
        ) -> float:  # design-decision-override test counter wraps the scorer
            nonlocal calls
            calls += 1
            return original(left, right)

        object.__setattr__(grouper, "_jaccard", counting)
        groups = grouper.group(records)
        assert len(groups) == 200
        assert calls == 0
