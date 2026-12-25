"""``VcsCommitResolver``: the run's git commit, never read on the event loop.

``RunContext`` used to run ``git rev-parse --short HEAD`` synchronously while
the engine built it, which blocked the event loop for the length of a
subprocess on every run, nested runs and loop iterations included.  The commit
is now resolved on a worker thread, once per process and working directory.
"""

from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

from pirn.core.knot import Knot
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.core.vcs_commit_resolver import VcsCommitResolver
from pirn.tapestry import Tapestry


@pytest.fixture(autouse=True)
def _fresh_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    # Every test starts as a fresh process would: nothing resolved yet.
    monkeypatch.setattr(VcsCommitResolver, "_resolved", {})


class _GitCalls:
    """Stands in for ``subprocess.run``: counts calls and answers as scripted."""

    def __init__(self, *, stdout: str = "abc1234\n", returncode: int = 0) -> None:
        self.stdout = stdout
        self.returncode = returncode
        self.raises: BaseException | None = None
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        self.calls.append({"args": args, **kwargs})
        if self.raises is not None:
            raise self.raises
        return subprocess.CompletedProcess(args, self.returncode, self.stdout, "")


@pytest.fixture
def git(monkeypatch: pytest.MonkeyPatch) -> _GitCalls:
    calls = _GitCalls()
    monkeypatch.setattr("pirn.core.vcs_commit_resolver.subprocess.run", calls)
    return calls


async def test_returns_the_short_head_sha_of_a_real_repository(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    identity = ["-c", "user.name=pirn", "-c", "user.email=pirn@example.invalid"]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(
        ["git", *identity, "commit", "-q", "--allow-empty", "-m", "init"],
        cwd=tmp_path,
        check=True,
    )
    expected = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    monkeypatch.chdir(tmp_path)

    # Act
    commit = await VcsCommitResolver.resolve()

    # Assert
    assert commit == expected
    assert commit


async def test_runs_git_in_the_working_directory_with_a_timeout(
    git: _GitCalls, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    monkeypatch.chdir(tmp_path)

    # Act
    commit = await VcsCommitResolver.resolve()

    # Assert
    assert commit == "abc1234"
    assert git.calls[0]["args"] == ["git", "rev-parse", "--short", "HEAD"]
    assert git.calls[0]["cwd"] == os.getcwd()
    assert git.calls[0]["timeout"] == 2.0


async def test_git_runs_once_per_process(git: _GitCalls) -> None:
    # Act
    first = await VcsCommitResolver.resolve()
    second = await VcsCommitResolver.resolve()

    # Assert
    assert first == second == "abc1234"
    assert len(git.calls) == 1


async def test_each_working_directory_is_resolved_on_its_own(
    git: _GitCalls, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    (tmp_path / "one").mkdir()
    (tmp_path / "two").mkdir()

    # Act
    monkeypatch.chdir(tmp_path / "one")
    await VcsCommitResolver.resolve()
    monkeypatch.chdir(tmp_path / "two")
    await VcsCommitResolver.resolve()
    await VcsCommitResolver.resolve()

    # Assert
    assert [Path(call["cwd"]).name for call in git.calls] == ["one", "two"]


async def test_concurrent_first_resolutions_start_git_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Arrange: git is held until every resolution has been requested, so all of
    # them miss the cache and race for the first resolution.
    release = threading.Event()
    calls: list[str] = []

    def _slow_head(cwd: str) -> str:
        calls.append(cwd)
        assert release.wait(timeout=10)
        return "abc1234"

    monkeypatch.setattr(VcsCommitResolver, "_read_head", _slow_head)
    resolutions = [asyncio.create_task(VcsCommitResolver.resolve()) for _ in range(5)]
    await asyncio.sleep(0)

    # Act
    release.set()
    commits = await asyncio.gather(*resolutions)

    # Assert
    assert commits == ["abc1234"] * 5
    assert len(calls) == 1


class _LoopProbe:
    """A git that cannot answer until a coroutine on the event loop has run.

    ``head`` stands in for reading HEAD: it signals that git started, then
    waits for ``mark_loop_ran``, a coroutine scheduled on the loop.  When git
    runs on a worker thread the loop is free, the coroutine runs, and git
    answers.  When git runs on the loop's own thread the loop is stuck inside
    it, the coroutine never runs, and git gives up with ``""``.
    """

    def __init__(self) -> None:
        self.git_started = threading.Event()
        self.loop_ran = threading.Event()
        self.git_threads: list[int] = []

    def head(self, cwd: str) -> str:
        self.git_threads.append(threading.get_ident())
        self.git_started.set()
        return "abc1234" if self.loop_ran.wait(timeout=10) else ""

    async def mark_loop_ran(self) -> None:
        assert await asyncio.to_thread(self.git_started.wait, 10)
        self.loop_ran.set()


async def test_resolving_never_blocks_the_event_loop(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange
    probe = _LoopProbe()
    monkeypatch.setattr(VcsCommitResolver, "_read_head", probe.head)
    marker = asyncio.create_task(probe.mark_loop_ran())

    # Act
    commit = await VcsCommitResolver.resolve()
    await marker

    # Assert
    assert commit == "abc1234"
    assert probe.git_threads != [threading.get_ident()]


async def test_a_non_zero_exit_is_an_empty_commit_without_a_warning(
    git: _GitCalls, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: not a repository, or a repository with no commit yet.
    git.returncode = 128
    git.stdout = ""

    # Act
    with caplog.at_level(logging.WARNING, logger="pirn.core.vcs_commit_resolver"):
        commit = await VcsCommitResolver.resolve()

    # Assert
    assert commit == ""
    assert caplog.records == []


async def test_git_raising_is_an_empty_commit_warned_about_once(
    git: _GitCalls, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange: git missing, or slower than the timeout.
    git.raises = FileNotFoundError("git")

    # Act
    with caplog.at_level(logging.WARNING, logger="pirn.core.vcs_commit_resolver"):
        first = await VcsCommitResolver.resolve()
        second = await VcsCommitResolver.resolve()

    # Assert: the failure is cached like an answer, so git is not retried
    # and the warning, with its traceback, appears once.
    assert first == second == ""
    assert len(git.calls) == 1
    assert len(caplog.records) == 1
    assert "runtime_info.vcs_commit will be empty" in caplog.records[0].getMessage()
    assert caplog.records[0].exc_info is not None


async def test_a_git_timeout_is_an_empty_commit(
    git: _GitCalls, caplog: pytest.LogCaptureFixture
) -> None:
    # Arrange
    git.raises = subprocess.TimeoutExpired(["git"], 2.0)

    # Act
    with caplog.at_level(logging.WARNING, logger="pirn.core.vcs_commit_resolver"):
        commit = await VcsCommitResolver.resolve()

    # Assert
    assert commit == ""
    assert len(caplog.records) == 1


async def test_a_removed_working_directory_is_an_empty_commit(
    git: _GitCalls, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Arrange
    def _gone() -> str:
        raise FileNotFoundError("cwd removed")

    monkeypatch.setattr("pirn.core.vcs_commit_resolver.os.getcwd", _gone)

    # Act
    commit = await VcsCommitResolver.resolve()

    # Assert
    assert commit == ""
    assert git.calls == []


class _One(Knot):
    async def process(self, **_: Any) -> int:
        return 1


async def test_a_run_records_the_resolved_commit(git: _GitCalls) -> None:
    # Arrange
    with Tapestry() as tapestry:
        _One(_config=KnotConfig(id="one"))

    # Act
    first = await tapestry.run(RunRequest())
    second = await tapestry.run(RunRequest())

    # Assert
    assert first.runtime_info["vcs_commit"] == "abc1234"
    assert second.runtime_info["vcs_commit"] == "abc1234"
    assert len(git.calls) == 1


async def test_a_run_keeps_the_loop_free_while_git_runs(monkeypatch: pytest.MonkeyPatch) -> None:
    # Arrange: as above, through a whole run -- the engine has to await the
    # resolution, not call git inline.
    probe = _LoopProbe()
    monkeypatch.setattr(VcsCommitResolver, "_read_head", probe.head)
    with Tapestry() as tapestry:
        _One(_config=KnotConfig(id="one"))
    marker = asyncio.create_task(probe.mark_loop_ran())

    # Act
    result = await tapestry.run(RunRequest())
    await marker

    # Assert
    assert result.succeeded
    assert result.runtime_info["vcs_commit"] == "abc1234"
