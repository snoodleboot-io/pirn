"""Per-run lineage identity is computed once per knot, not once per run (PIR-904).

``LineageRecorder.record_lineage`` asks for a knot's source record, config hash
and literal-values hash on every run.  The source record re-read (and on Python
3.11/3.12 re-parsed) the knot's whole module each time; the hashes re-dumped
and re-hashed unchanged values.  These pin that each is computed once and that
the cached answer is the one a fresh computation gives.
"""

from __future__ import annotations

import gc
import inspect
import unittest
import unittest.mock
from typing import Any

from pirn.core.content_hasher import ContentHasher
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.knot_source_record import KnotSourceRecord
from pirn.engine.lineage_recorder import LineageRecorder
from pirn.recording.invocation_identity import InvocationIdentity


class _Scaled(Knot):
    async def process(self, factor: Any, **_: Any) -> Any:
        return factor


class _CountingHasher:
    """Counts ``ContentHasher.hash`` calls while delegating to the real one."""

    def __init__(self) -> None:
        self.calls = 0
        self._real = ContentHasher.hash

    def __call__(self, value: Any, *, strict: bool = False) -> str:
        self.calls += 1
        return self._real(value, strict=strict)


class TestKnotSourceRecordIsCapturedOncePerClass(unittest.TestCase):
    def test_a_second_request_reads_no_source(self) -> None:
        # Arrange
        knot = _Scaled(factor=1, _config=KnotConfig(id="a"))
        other = _Scaled(factor=2, _config=KnotConfig(id="b"))
        real_getsource = inspect.getsource
        reads: list[object] = []

        # design-decision-override: a spy that wraps the real function needs its closure.
        def counting_getsource(obj: Any) -> str:
            reads.append(obj)
            return real_getsource(obj)

        KnotSourceRecord.from_knot(knot, "v-first")

        # Act
        with unittest.mock.patch.object(inspect, "getsource", counting_getsource):
            again = KnotSourceRecord.from_knot(knot, "v-first")
            sibling = KnotSourceRecord.from_knot(other, "v-first")

        # Assert
        self.assertEqual(reads, [])
        self.assertIs(again, sibling)

    def test_the_cached_record_equals_a_fresh_capture(self) -> None:
        # Arrange
        knot = _Scaled(factor=1, _config=KnotConfig(id="a"))

        # Act
        cached = KnotSourceRecord.from_knot(knot, "v-fresh")
        fresh = KnotSourceRecord._capture(_Scaled, "v-fresh")

        # Assert
        self.assertEqual(cached, fresh)
        self.assertIsNotNone(cached)

    def test_each_pirn_version_gets_its_own_record(self) -> None:
        # Arrange
        knot = _Scaled(factor=1, _config=KnotConfig(id="a"))

        # Act
        first = KnotSourceRecord.from_knot(knot, "v1")
        second = KnotSourceRecord.from_knot(knot, "v2")

        # Assert
        assert first is not None and second is not None
        self.assertNotEqual(first.source_hash, second.source_hash)
        self.assertEqual(second.pirn_version, "v2")

    def test_a_class_without_source_is_remembered_as_none(self) -> None:
        # Arrange
        namespace: dict[str, Any] = {"Knot": Knot, "Any": Any}
        # Built with exec so inspect can find no source for the class.
        exec(
            "class Dynamic(Knot):\n"
            "    async def process(self, **_: Any) -> int:\n"
            "        return 1\n",
            namespace,
        )
        knot = namespace["Dynamic"](_config=KnotConfig(id="dyn"))

        # Act
        first = KnotSourceRecord.from_knot(knot, "v")
        with unittest.mock.patch.object(inspect, "getsource", side_effect=AssertionError):
            second = KnotSourceRecord.from_knot(knot, "v")

        # Assert
        self.assertIsNone(first)
        self.assertIsNone(second)


class TestConfigHashIsComputedOncePerConfig(unittest.TestCase):
    def test_a_second_request_hashes_nothing_and_agrees(self) -> None:
        # Arrange
        config = KnotConfig(id="cfg", tags=("t",), description="d")
        knot = _Scaled(factor=1, _config=config)
        copy = knot.run_scoped_copy()
        first = LineageRecorder.config_hash(knot)
        counter = _CountingHasher()

        # Act
        with unittest.mock.patch.object(ContentHasher, "hash", counter):
            again = LineageRecorder.config_hash(copy)

        # Assert
        self.assertEqual(counter.calls, 0)
        self.assertEqual(again, first)
        self.assertEqual(first, ContentHasher.hash(config.model_dump(mode="json")))

    def test_an_equal_but_distinct_config_is_hashed_on_its_own(self) -> None:
        # Arrange
        LineageRecorder.config_hash(_Scaled(factor=1, _config=KnotConfig(id="same")))
        counter = _CountingHasher()

        # Act
        with unittest.mock.patch.object(ContentHasher, "hash", counter):
            LineageRecorder.config_hash(_Scaled(factor=1, _config=KnotConfig(id="same")))

        # Assert
        self.assertEqual(counter.calls, 1)

    def test_a_dead_config_leaves_no_entry(self) -> None:
        # Arrange
        before = len(LineageRecorder._config_hashes)
        LineageRecorder.config_hash(_Scaled(factor=1, _config=KnotConfig(id="gone")))

        # Act
        gc.collect()

        # Assert
        self.assertEqual(len(LineageRecorder._config_hashes), before)


class TestConfigValuesHashCachesOnlyImmutableLiterals(unittest.TestCase):
    def test_immutable_literals_are_hashed_once_per_knot(self) -> None:
        # Arrange
        knot = _Scaled(factor=("a", 3, 2.5, None, b"x"), _config=KnotConfig(id="lit"))
        first = InvocationIdentity.config_values_hash(knot)
        counter = _CountingHasher()

        # Act
        with unittest.mock.patch.object(ContentHasher, "hash", counter):
            again = InvocationIdentity.config_values_hash(knot.run_scoped_copy())

        # Assert
        self.assertEqual(counter.calls, 0)
        self.assertEqual(again, first)
        self.assertEqual(first, ContentHasher.hash(dict(knot.config_values)))

    def test_a_mutable_literal_is_hashed_every_time(self) -> None:
        # Arrange: a list can change in place between runs, so it is never cached.
        values = [1, 2]
        knot = _Scaled(factor=values, _config=KnotConfig(id="mut", validate_io=False))
        first = InvocationIdentity.config_values_hash(knot)

        # Act
        values.append(3)
        second = InvocationIdentity.config_values_hash(knot)

        # Assert
        self.assertNotEqual(first, second)
        self.assertEqual(second, ContentHasher.hash({"factor": [1, 2, 3]}))

    def test_a_str_subclass_literal_is_not_cached(self) -> None:
        # Arrange: only exact builtin types are trusted to keep their canonical form.
        class Tagged(str):
            pass

        knot = _Scaled(factor=Tagged("x"), _config=KnotConfig(id="sub", validate_io=False))
        InvocationIdentity.config_values_hash(knot)
        counter = _CountingHasher()

        # Act
        with unittest.mock.patch.object(ContentHasher, "hash", counter):
            InvocationIdentity.config_values_hash(knot)

        # Assert
        self.assertEqual(counter.calls, 1)


if __name__ == "__main__":
    unittest.main()
