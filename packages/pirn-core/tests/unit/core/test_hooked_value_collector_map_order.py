"""Hooked mapping entries are ordered by key label without changing the order (PIR-904).

``HookedValueCollector`` sorted a mapping's contributing entries by dumping each
whole entry to JSON.  It now dumps just the key's label and falls back to the
whole entry only where labels tie.  The order -- and so every hash -- must be
exactly the old one.
"""

from __future__ import annotations

import random
import unittest
from typing import Any

from pirn.core.content_hasher import ContentHasher
from pirn.core.hooked_value_collector import HookedValueCollector


class _Hooked:
    def __init__(self, canonical: Any) -> None:
        self._canonical = canonical

    def __pirn_canonical__(self) -> Any:
        return self._canonical


class TestMapEntriesSortExactlyAsBefore(unittest.TestCase):
    @staticmethod
    def _random_label(rng: random.Random) -> object:
        choice = rng.randrange(7)
        if choice == 0:
            return None  # every non-leaf key labels None: ties
        if choice == 1:
            return ["float", float("nan")]  # two nan keys share a label
        if choice == 2:
            return ["str", rng.choice(["a", "ab", 'a"', "a\\", "é", "a b", ""])]
        if choice == 3:
            return ["int", rng.randrange(-20, 20)]
        if choice == 4:
            return ["bool", rng.random() < 0.5]
        if choice == 5:
            return ["bytes", rng.choice(["", "00", "0a", "ff"])]
        return ["float", rng.choice([0.5, -1.0, 1e300, float("inf")])]

    def test_label_order_matches_whole_entry_order_on_random_entries(self) -> None:
        # Arrange
        rng = random.Random(904)
        for _ in range(500):
            entries: list[list[object]] = [
                [
                    self._random_label(rng),
                    [rng.choice(["k", "z", {"a": 1}])] if rng.random() < 0.3 else [],
                    [rng.choice(["v", "w", [1, 2], {"b": None}])],
                ]
                for _ in range(rng.randrange(0, 12))
            ]

            # Act
            ordered = HookedValueCollector._sorted_by_label(list(entries))

            # Assert: same objects in the same order as the single whole-entry sort.
            expected = sorted(entries, key=HookedValueCollector._sort_key)
            self.assertEqual([id(e) for e in ordered], [id(e) for e in expected])

    def test_hash_of_a_mapping_with_hooked_values_is_unchanged(self) -> None:
        # Arrange: str keys, tuple keys (label None) and hooked keys and values.
        value = {
            "b": _Hooked({"conn": 2}),
            "a": _Hooked({"conn": 1}),
            ("t", 1): _Hooked("x"),
            ("t", 0): _Hooked("y"),
            _Hooked("key"): 3,
        }

        # Act
        digest = ContentHasher.hash(value)

        # Assert: pinned from the implementation before PIR-904.
        self.assertEqual(digest, type(self)._pinned_digest)

    _pinned_digest = "sha256:8a41bb048bdf85611fed4752a84572ad270172f50cad99cc78133dd620c88fef"


if __name__ == "__main__":
    unittest.main()
