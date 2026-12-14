"""Replay refuses a knot whose connector literal was swapped (PIR-848, PIR-852, PIR-853).

Regression for two false matches on ``main``:

* two connectors of one class hashed equal whatever endpoint they pointed at,
  so a recording made against endpoint A was served to a run configured with B;
* once hashing was keyed on ``id()``, a connector built after the recorded one
  was freed usually landed at the same address and was served A's output.

* a connector inside a pydantic model literal hashed through the model's dump,
  i.e. its per-class audit view, so ``Settings(connector=b)`` was served the
  recording made with ``Settings(connector=a)`` (PIR-853).

Replay must refuse, never substitute.
"""

from __future__ import annotations

from typing import Any, ClassVar

import pytest
from pydantic import BaseModel, ConfigDict

from pirn.connectors.http_connector import HttpConnector
from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.recording.replay_mismatch_error import ReplayMismatchError
from pirn.recording.replay_session import ReplaySession
from pirn.tapestry import Tapestry
from tests.unit.core.identity_reuse_subprocess import IdentityReuseSubprocess


class FetchesFrom(Knot):
    """Holds a connector as a literal and reports the endpoint it would call."""

    invocations: ClassVar[list[str]] = []

    def __init__(self, *, connector: HttpConnector, **kwargs: Any) -> None:
        super().__init__(connector=connector, **kwargs)

    async def process(self, connector: HttpConnector, **_: Any) -> str:
        endpoint = str(connector._base_url)
        FetchesFrom.invocations.append(endpoint)
        return endpoint


class Settings(BaseModel):
    """A pydantic model literal that carries the connector."""

    model_config = ConfigDict(arbitrary_types_allowed=True)
    connector: HttpConnector


class FetchesWithSettings(Knot):
    """Holds a ``Settings`` model as a literal and reports the endpoint it would call."""

    def __init__(self, *, settings: Settings, **kwargs: Any) -> None:
        super().__init__(settings=settings, **kwargs)

    async def process(self, settings: Settings, **_: Any) -> str:
        endpoint = str(settings.connector._base_url)
        FetchesFrom.invocations.append(endpoint)
        return endpoint


@pytest.fixture(autouse=True)
def _clear_invocations() -> None:
    FetchesFrom.invocations.clear()


async def test_replay_refuses_when_the_connector_points_at_another_endpoint() -> None:
    # Arrange — record against endpoint A.
    endpoint_a = HttpConnector(base_url="https://a.example/v1")
    with Tapestry() as recorded:
        FetchesFrom(connector=endpoint_a, _config=KnotConfig(id="fetch"))
    original = await recorded.run(RunRequest())

    endpoint_b = HttpConnector(base_url="https://b.example/v1")
    with Tapestry(history=recorded.history, data_store=recorded.data_store) as swapped:
        FetchesFrom(connector=endpoint_b, _config=KnotConfig(id="fetch"))
    session = await ReplaySession.from_history(history=recorded.history, run_id=original.run_id)

    # Act / Assert
    with pytest.raises(ReplayMismatchError) as caught:
        await swapped.run(RunRequest(), replay=session)
    assert caught.value.knot_id == "fetch"
    assert FetchesFrom.invocations == ["https://a.example/v1"]


async def test_replay_refuses_an_identically_configured_separate_connector() -> None:
    # Arrange — identity semantics: equal config is still another connector.
    with Tapestry() as recorded:
        FetchesFrom(
            connector=HttpConnector(base_url="https://a.example/v1"), _config=KnotConfig(id="fetch")
        )
    original = await recorded.run(RunRequest())

    with Tapestry(history=recorded.history, data_store=recorded.data_store) as rebuilt:
        FetchesFrom(
            connector=HttpConnector(base_url="https://a.example/v1"), _config=KnotConfig(id="fetch")
        )
    session = await ReplaySession.from_history(history=recorded.history, run_id=original.run_id)

    # Act / Assert
    with pytest.raises(ReplayMismatchError):
        await rebuilt.run(RunRequest(), replay=session)


async def test_replay_still_serves_when_the_same_connector_is_reused() -> None:
    # Arrange
    endpoint_a = HttpConnector(base_url="https://a.example/v1")
    with Tapestry() as tapestry:
        FetchesFrom(connector=endpoint_a, _config=KnotConfig(id="fetch"))
    original = await tapestry.run(RunRequest())
    session = await ReplaySession.from_history(history=tapestry.history, run_id=original.run_id)

    # Act
    replayed = await tapestry.run(RunRequest(), replay=session)

    # Assert — served from the recording, the knot did not run again.
    assert replayed.outputs["fetch"] == "https://a.example/v1"
    assert FetchesFrom.invocations == ["https://a.example/v1"]


def test_replay_never_serves_a_connector_built_after_the_recorded_one_was_freed() -> None:
    # Arrange — record with connector A, drop everything but history and data
    # store, gc.collect(), build B (usually at A's address), replay. Runs in a
    # clean interpreter: a coverage-traced suite heap stops address reuse.

    # Act — 100 iterations: each is two full tapestry runs, and reuse lands
    # on ~99% of them, so the loop still sees ~100 chances to serve A's
    # recording to B; the regression it guards does so on every reuse.
    tally = IdentityReuseSubprocess.run("connector_replay", 100)

    # Assert — the loop only proves something if addresses were really reused;
    # a collision here means replay SERVED A's recording to B.
    assert tally["reuses"] > 0, f"no address was reused; the loop tested nothing: {tally}"
    assert tally["collisions"] == 0, tally


async def test_replay_refuses_when_a_model_literal_holds_another_connector() -> None:
    # Arrange — record with Settings(connector=a).
    with Tapestry() as recorded:
        FetchesWithSettings(
            settings=Settings(connector=HttpConnector(base_url="https://a.example/v1")),
            _config=KnotConfig(id="fetch"),
        )
    original = await recorded.run(RunRequest())

    with Tapestry(history=recorded.history, data_store=recorded.data_store) as swapped:
        FetchesWithSettings(
            settings=Settings(connector=HttpConnector(base_url="https://b.example/v1")),
            _config=KnotConfig(id="fetch"),
        )
    session = await ReplaySession.from_history(history=recorded.history, run_id=original.run_id)

    # Act / Assert — on main this served "https://a.example/v1" to the B run.
    with pytest.raises(ReplayMismatchError) as caught:
        await swapped.run(RunRequest(), replay=session)
    assert caught.value.knot_id == "fetch"
    assert FetchesFrom.invocations == ["https://a.example/v1"]


async def test_replay_still_serves_a_model_literal_holding_the_same_connector() -> None:
    # Arrange
    settings = Settings(connector=HttpConnector(base_url="https://a.example/v1"))
    with Tapestry() as tapestry:
        FetchesWithSettings(settings=settings, _config=KnotConfig(id="fetch"))
    original = await tapestry.run(RunRequest())
    session = await ReplaySession.from_history(history=tapestry.history, run_id=original.run_id)

    # Act
    replayed = await tapestry.run(RunRequest(), replay=session)

    # Assert
    assert replayed.outputs["fetch"] == "https://a.example/v1"
    assert FetchesFrom.invocations == ["https://a.example/v1"]
