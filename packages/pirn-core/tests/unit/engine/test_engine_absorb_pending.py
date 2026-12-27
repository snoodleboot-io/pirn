"""Engine._absorb_pending must not lose a registration that races the drain.

Under ``ThreadDispatcher`` a knot on a worker thread can register a newcomer
while the engine loop is draining ``pending_new``.  The drain used to copy
the list and then clear it, so a registration landing between the two was
dropped (PIR-841).
"""

from __future__ import annotations

import unittest
import unittest.mock
from collections.abc import Iterator
from typing import Any, SupportsIndex, overload

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_context import RunContext
from pirn.engine.engine import Engine
from pirn.engine.scheduling.dependency_tracker import DependencyTracker
from pirn.engine.shed.cycle_detector import CycleDetector
from pirn.engine.shed.shed import Shed
from pirn.engine.shed.shed_error import ShedError


def _param(knot_id: str) -> Parameter:
    return Parameter(knot_id, int, default=1, _config=KnotConfig(id=knot_id))


class _RacingPending(list[Knot]):
    """A ``pending_new`` that receives one more registration mid-snapshot.

    The extra knot is appended the first time the engine reads the list's
    contents, which is exactly where a worker thread's ``append`` can land.
    """

    def __init__(self, first: Knot, racer: Knot) -> None:
        super().__init__([first])
        self._racer: Knot | None = racer

    def _race(self) -> None:
        if self._racer is not None:
            racer, self._racer = self._racer, None
            super().append(racer)

    def __iter__(self) -> Iterator[Knot]:
        items = list(super().__iter__())
        self._race()
        return iter(items)

    @overload
    def __getitem__(self, index: SupportsIndex) -> Knot: ...

    @overload
    def __getitem__(self, index: slice) -> list[Knot]: ...

    def __getitem__(self, index: Any) -> Any:
        items = super().__getitem__(index)
        self._race()
        return items


class TestAbsorbPendingDrain(unittest.TestCase):
    def test_a_registration_landing_during_the_drain_is_kept(self) -> None:
        # Arrange
        root = _param("root")
        shed = Shed.from_terminals([root])
        tracker = DependencyTracker(shed)
        ctx = RunContext(
            run_id="run-a", terminals_requested=["root"], dispatcher_name="test", vcs_commit=""
        )
        first, racer = _param("first"), _param("racer")
        pending = _RacingPending(first, racer)

        # Act
        ready = Engine()._absorb_pending(shed, pending, {}, {}, ctx, tracker)

        # Assert: `first` was merged, and `racer` is still queued for the
        # next drain rather than silently discarded.
        self.assertEqual(ready, ["first"])
        self.assertEqual(list.__iter__(pending).__next__(), racer)
        self.assertEqual(len(pending), 1)


class TestAbsorbPendingIsProportionalToTheBatch(unittest.TestCase):
    """PIR-904: each merge re-bound, re-checked and re-sorted the whole shed."""

    @staticmethod
    def _run_over(knot_ids: list[str]) -> tuple[Shed, DependencyTracker, RunContext]:
        shed = Shed.from_terminals([_param(knot_id) for knot_id in knot_ids])
        ctx = RunContext(
            run_id="run-a", terminals_requested=knot_ids, dispatcher_name="test", vcs_commit=""
        )
        Engine()._bind_parameters(shed, ctx)
        return shed, DependencyTracker(shed), ctx

    def test_only_the_newcomer_is_bound_and_cycle_checked(self) -> None:
        # Arrange
        shed, tracker, ctx = self._run_over([f"p{i}" for i in range(50)])
        bound: list[str] = []
        roots: list[list[str]] = []
        real_bound_copy = Parameter.bound_copy
        real_detect = CycleDetector.detect
        late = _param("late")

        # design-decision-override: a spy that wraps the real method needs its closure.
        def spy_bound_copy(self_: Parameter, value: Any) -> Parameter:
            bound.append(self_.knot_id)
            return real_bound_copy(self_, value)

        # design-decision-override: a spy that wraps the real method needs its closure.
        def spy_detect(knot_ids: list[str], children_by_parent: dict[str, list[str]]) -> bool:
            roots.append(list(knot_ids))
            return real_detect(knot_ids, children_by_parent)

        # Act
        with (
            unittest.mock.patch.object(Parameter, "bound_copy", spy_bound_copy),
            unittest.mock.patch.object(CycleDetector, "detect", staticmethod(spy_detect)),
        ):
            ready = Engine()._absorb_pending(shed, [late], {}, {}, ctx, tracker)

        # Assert
        self.assertEqual(ready, ["late"])
        self.assertEqual(bound, ["late"])
        self.assertEqual(roots, [["late"]])
        self.assertIsNot(shed.knots["late"], late)

    def test_a_newcomer_already_named_as_a_parent_is_refused(self) -> None:
        # Arrange: the shed claims `ghost` already has a child, which the
        # batch-local cycle check relies on never happening.
        shed, tracker, ctx = self._run_over(["root"])
        shed.children_by_parent["ghost"] = ["root"]

        # Act / Assert
        with self.assertRaisesRegex(ShedError, "'ghost' arrived mid-run but knots already"):
            Engine()._absorb_pending(shed, [_param("ghost")], {}, {}, ctx, tracker)
