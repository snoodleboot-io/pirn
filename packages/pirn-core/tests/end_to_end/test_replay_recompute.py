"""Replay of values the recording did not store (PIR-885).

A knot set to ``ValueRetentionMode.RECOMPUTE``, or whose value its store
declined as oversize, records an output hash and no value.  On replay such a
knot is re-executed on its replayed inputs and served only if the new output
hashes to the recorded one.  These tests prove each half by observation — a
call log, a store probe — rather than by comparing outputs alone.
"""

from __future__ import annotations

import random
from typing import Any, ClassVar

import pytest

from pirn.backends.in_memory.in_memory_data_store import InMemoryDataStore
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.parameter import Parameter
from pirn.core.run_request import RunRequest
from pirn.core.value_retention_mode import ValueRetentionMode
from pirn.recording.replay_mismatch_error import ReplayMismatchError
from pirn.recording.replay_session import ReplaySession
from pirn.recording.replay_value_unavailable_error import ReplayValueUnavailableError
from pirn.tapestry import Tapestry


class Step(Knot):
    """Adds one to its input and logs each real execution by knot id."""

    calls: ClassVar[list[str]] = []

    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> int:
        Step.calls.append(self.knot_id)
        return x + 1


class Noisy(Knot):
    """Nondeterministic: a fresh random number every execution."""

    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> float:
        return x + random.random()


class FailsOnSecondCall(Knot):
    """Succeeds once, then raises — a knot whose recompute breaks."""

    calls: ClassVar[int] = 0

    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> str:
        FailsOnSecondCall.calls += 1
        if FailsOnSecondCall.calls > 1:
            raise ConnectionError("upstream went away")
        # Not ``x`` itself: the parameter's stored value would share its hash,
        # and replay would serve that instead of recomputing.
        return f"fetched:{x}"


class Payload(Knot):
    """Emits a string of ``size`` bytes, to trip a store's size limit."""

    calls: ClassVar[int] = 0

    def __init__(self, x: Knot, **kwargs: Any) -> None:
        super().__init__(x=x, **kwargs)

    async def process(self, x: int, **_: Any) -> str:
        Payload.calls += 1
        return "y" * x


@pytest.fixture(autouse=True)
def _reset_logs() -> None:
    Step.calls.clear()
    FailsOnSecondCall.calls = 0
    Payload.calls = 0


def _recompute(knot_id: str) -> KnotConfig:
    return KnotConfig(id=knot_id, value_retention=ValueRetentionMode.RECOMPUTE)


async def _replay(tapestry: Tapestry, run_id: str, x: int) -> Any:
    session = await ReplaySession.from_history(history=tapestry.history, run_id=run_id)
    return await tapestry.run(RunRequest(parameters={"x": x}), replay=session)


async def test_a_recompute_knot_with_a_matching_hash_is_re_executed_and_served() -> None:
    # Arrange
    with Tapestry() as tapestry:
        Step(x=Parameter(name="x", type_=int), _config=_recompute("step"))
    original = await tapestry.run(RunRequest(parameters={"x": 1}))
    row = {r.knot_id: r for r in original.lineage}["step"]
    assert row.output_hash is not None
    assert not await tapestry.data_store.has(row.output_hash)
    Step.calls.clear()

    # Act
    replayed = await _replay(tapestry, original.run_id, 1)

    # Assert — it ran again (nothing to serve), matched, and was served.
    assert Step.calls == ["step"]
    assert replayed.succeeded
    assert replayed.outputs["step"] == 2
    replay_row = {r.knot_id: r for r in replayed.lineage}["step"]
    assert replay_row.output_hash == row.output_hash
    assert replay_row.extra["replayed_from_run_id"] == original.run_id
    assert replay_row.value_stored is False


async def test_a_nondeterministic_recompute_knot_raises_a_mismatch_naming_it() -> None:
    # Arrange
    with Tapestry() as tapestry:
        Noisy(x=Parameter(name="x", type_=int), _config=_recompute("noisy"))
    original = await tapestry.run(RunRequest(parameters={"x": 1}))

    # Act / Assert
    with pytest.raises(ReplayMismatchError, match="nondeterministic") as caught:
        await _replay(tapestry, original.run_id, 1)
    assert caught.value.knot_id == "noisy"
    assert "'noisy'" in str(caught.value)
    assert "value_retention=ValueRetentionMode.STORE" in str(caught.value)


async def test_a_chain_of_three_recompute_knots_recomputes_in_topological_order() -> None:
    # Arrange — x -> a -> b -> c, none of a/b/c stored.
    with Tapestry() as tapestry:
        a = Step(x=Parameter(name="x", type_=int), _config=_recompute("a"))
        b = Step(x=a, _config=_recompute("b"))
        Step(x=b, _config=_recompute("c"))
    original = await tapestry.run(RunRequest(parameters={"x": 10}))
    for row in original.lineage:
        if row.knot_id in {"a", "b", "c"}:
            assert row.value_stored is False
            assert row.output_hash is not None
            assert not await tapestry.data_store.has(row.output_hash)
    Step.calls.clear()

    # Act
    replayed = await _replay(tapestry, original.run_id, 10)

    # Assert — each link recomputed once, parents first, and verified.
    assert Step.calls == ["a", "b", "c"]
    assert replayed.outputs["c"] == 13
    recorded = {r.knot_id: r.output_hash for r in original.lineage}
    assert {r.knot_id: r.output_hash for r in replayed.lineage} == recorded


async def test_a_value_present_in_the_store_is_served_without_recomputing() -> None:
    # Arrange — record a RECOMPUTE knot, then put its value in the store the way
    # an earlier STORE run of the same value would have.
    with Tapestry() as tapestry:
        Step(x=Parameter(name="x", type_=int), _config=_recompute("step"))
    original = await tapestry.run(RunRequest(parameters={"x": 4}))
    row = {r.knot_id: r for r in original.lineage}["step"]
    assert row.output_hash is not None
    await tapestry.data_store.put(row.output_hash, 5)
    Step.calls.clear()

    # Act
    replayed = await _replay(tapestry, original.run_id, 4)

    # Assert
    assert Step.calls == []
    assert replayed.outputs["step"] == 5


async def test_a_recompute_that_fails_raises_a_mismatch_with_the_failure() -> None:
    # Arrange
    with Tapestry() as tapestry:
        FailsOnSecondCall(x=Parameter(name="x", type_=int), _config=_recompute("flaky"))
    original = await tapestry.run(RunRequest(parameters={"x": 3}))

    # Act / Assert
    with pytest.raises(ReplayMismatchError, match="ConnectionError") as caught:
        await _replay(tapestry, original.run_id, 3)
    assert caught.value.knot_id == "flaky"


async def test_a_stored_value_that_vanished_is_still_unavailable_not_recomputed() -> None:
    # Arrange — STORE knot; its value is scrubbed after the run.
    with Tapestry() as tapestry:
        Step(x=Parameter(name="x", type_=int), _config=KnotConfig(id="step"))
    original = await tapestry.run(RunRequest(parameters={"x": 1}))
    row = {r.knot_id: r for r in original.lineage}["step"]
    assert row.value_stored is True
    assert row.output_hash is not None
    await tapestry.data_store.scrub(row.output_hash)
    Step.calls.clear()

    # Act / Assert — never declared safe to re-run, so it is not re-run.
    with pytest.raises(ReplayValueUnavailableError):
        await _replay(tapestry, original.run_id, 1)
    assert Step.calls == []


async def test_an_oversize_store_value_is_downgraded_and_recomputed_on_replay() -> None:
    # Arrange — a STORE knot whose value exceeds the store's size limit.
    store = InMemoryDataStore(max_value_bytes=1_000)
    with Tapestry(data_store=store) as tapestry:
        Payload(x=Parameter(name="x", type_=int), _config=KnotConfig(id="big"))
    original = await tapestry.run(RunRequest(parameters={"x": 5_000}))
    row = {r.knot_id: r for r in original.lineage}["big"]
    assert row.value_stored is False
    assert row.extra["value_not_stored"] == "store_declined"
    assert row.output_hash is not None
    assert not await store.has(row.output_hash)

    # Act
    replayed = await _replay(tapestry, original.run_id, 5_000)

    # Assert
    assert Payload.calls == 2
    assert replayed.outputs["big"] == "y" * 5_000
