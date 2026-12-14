"""Which events release to PyPI, which dry-run to TestPyPI, which only build (PIR-877)."""

from __future__ import annotations

import importlib.util
import json
import re
import urllib.error
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from types import ModuleType

import pytest

_repo = Path(__file__).resolve().parents[2]
_script = _repo / ".github" / "scripts" / "calculate_version.py"
_workflow = _repo / ".github" / "workflows" / "publish.yml"

Calculate = Callable[..., tuple[str, bool, bool]]


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("calculate_version", _script)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def calculate(monkeypatch: pytest.MonkeyPatch) -> Calculate:
    """Run `calculate_version()` for one GitHub event, with PyPI at 0.10."""
    module = _load()
    monkeypatch.setattr(module, "get_pypi_version", lambda package: (0, 10))
    monkeypatch.setattr(module, "MAJOR_VERSION", 0)
    monkeypatch.setattr(module, "GITHUB_RUN_NUMBER", "42")

    def run(event: str, ref: str, base_ref: str = "", action: str = "") -> tuple[str, bool, bool]:
        monkeypatch.setattr(module, "GITHUB_EVENT_NAME", event)
        monkeypatch.setattr(module, "GITHUB_REF", ref)
        monkeypatch.setattr(module, "GITHUB_BASE_REF", base_ref)
        monkeypatch.setattr(module, "GITHUB_EVENT_ACTION", action)
        return module.calculate_version()

    return run


def test_push_to_main_builds_the_release_version_and_publishes_nowhere(
    calculate: Calculate,
) -> None:
    # Before PIR-877 this returned pypi=True, and 271 of 275 completed push runs
    # ended cancelled, waiting on a `pypi` approval nobody gave.
    version, testpypi, pypi = calculate("push", "refs/heads/main")

    assert (version, testpypi, pypi) == ("0.11.0", False, False)


def test_dispatch_on_main_is_the_pypi_release(calculate: Calculate) -> None:
    version, testpypi, pypi = calculate("workflow_dispatch", "refs/heads/main")

    assert (version, testpypi, pypi) == ("0.11.0", False, True)


def test_dispatch_on_another_branch_only_builds_a_dev_version(calculate: Calculate) -> None:
    version, testpypi, pypi = calculate("workflow_dispatch", "refs/heads/feature/x")

    assert (testpypi, pypi) == (False, False)
    assert re.fullmatch(r"0\.11\.0\.dev\d{6}", version)


def test_pull_request_to_main_dry_runs_to_testpypi(calculate: Calculate) -> None:
    version, testpypi, pypi = calculate("pull_request", "refs/pull/403/merge", base_ref="main")

    assert (version, testpypi, pypi) == ("0.11.403.dev42", True, False)


def test_closed_pull_request_never_releases(calculate: Calculate) -> None:
    # The old rule released on a merged (`closed`) PR to main: dead only because the
    # workflow does not subscribe to `closed`, and a second implicit release
    # trigger the day it did.
    _, testpypi, pypi = calculate(
        "pull_request", "refs/pull/403/merge", base_ref="main", action="closed"
    )

    assert (testpypi, pypi) == (False, False)


def test_publish_pypi_job_itself_requires_a_dispatch_on_main() -> None:
    # The workflow repeats the rule so a script change alone cannot put PyPI
    # approvals back on push runs.
    lines = _workflow.read_text(encoding="utf-8").splitlines()
    start = lines.index("  publish-pypi:")
    end = next(i for i in range(start + 1, len(lines)) if re.match(r"^  [a-z-]+:\s*$", lines[i]))
    job = "\n".join(line for line in lines[start:end] if not line.strip().startswith("#"))

    assert "github.event_name == 'workflow_dispatch'" in job
    assert "github.ref == 'refs/heads/main'" in job
    assert "name: pypi" in job
    # Whoever approves the deployment sees the version they are approving.
    assert "needs.build.outputs.version" in job.split("steps:")[0]


def test_release_build_requires_main_ci_green_for_the_commit() -> None:
    text = _workflow.read_text(encoding="utf-8")

    assert "CI status (all green)" in text
    assert "checks: read" in text


# --------------------------------------------------- PyPI unreachable (PIR-877)

Setup = Callable[[str, str, list[object]], tuple[ModuleType, list[str]]]


class _Response:
    def __init__(self, version: str) -> None:
        self._body = json.dumps({"info": {"version": version}}).encode()

    def __enter__(self) -> _Response:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def read(self) -> bytes:
        return self._body


def _http_error(code: int) -> urllib.error.HTTPError:
    return urllib.error.HTTPError("https://pypi.org/pypi/pirn-core/json", code, "", Message(), None)


@pytest.fixture
def against_pypi(monkeypatch: pytest.MonkeyPatch) -> Setup:
    """Load the script for one event, with PyPI answering from `answers` in order.

    Each answer is a version string (a 200) or an exception to raise; the last one
    repeats. Returns the module and the URLs it requested; retries do not sleep.
    """

    def setup(event: str, ref: str, answers: list[object]) -> tuple[ModuleType, list[str]]:
        module = _load()
        for name, value in {
            "MAJOR_VERSION": 0,
            "PACKAGE_NAME": "pirn-core",
            "GITHUB_EVENT_NAME": event,
            "GITHUB_REF": ref,
            "GITHUB_BASE_REF": "main" if event == "pull_request" else "",
            "GITHUB_EVENT_ACTION": "",
            "GITHUB_RUN_NUMBER": "42",
        }.items():
            monkeypatch.setattr(module, name, value)
        requested: list[str] = []
        pending = list(answers)

        def urlopen(url: str, timeout: float) -> _Response:
            requested.append(url)
            answer = pending.pop(0) if len(pending) > 1 else pending[0]
            if isinstance(answer, BaseException):
                raise answer
            return _Response(str(answer))

        monkeypatch.setattr(module.urllib.request, "urlopen", urlopen)
        monkeypatch.setattr(module.time, "sleep", lambda seconds: None)
        return module, requested

    return setup


@pytest.mark.parametrize(
    "failure",
    [TimeoutError("timed out"), _http_error(503), urllib.error.URLError("no route")],
    ids=["timeout", "5xx", "network"],
)
def test_release_refuses_to_run_when_pypi_cannot_answer(
    against_pypi: Setup, failure: Exception
) -> None:
    # This used to return None, and the release built and uploaded 0.0.0.
    module, requested = against_pypi("workflow_dispatch", "refs/heads/main", [failure])

    with pytest.raises(module.PypiUnavailableError, match="refusing to release"):
        module.calculate_version()
    assert len(requested) == 1 + len(module.PYPI_RETRY_DELAYS)


def test_release_command_exits_non_zero_when_pypi_cannot_answer(against_pypi: Setup) -> None:
    module, _ = against_pypi("workflow_dispatch", "refs/heads/main", [_http_error(502)])

    with pytest.raises(SystemExit) as exited:
        module.main()

    assert exited.value.code == 1


def test_release_retries_a_transient_failure(against_pypi: Setup) -> None:
    module, requested = against_pypi(
        "workflow_dispatch", "refs/heads/main", [_http_error(503), TimeoutError(), "0.10.0"]
    )

    assert module.calculate_version() == ("0.11.0", False, True)
    assert len(requested) == 3


def test_release_of_a_project_pypi_does_not_have_starts_at_minor_zero(
    against_pypi: Setup,
) -> None:
    # A 404 is PyPI's answer, not a failure: the project's first release.
    module, requested = against_pypi("workflow_dispatch", "refs/heads/main", [_http_error(404)])

    assert module.calculate_version() == ("0.0.0", False, True)
    assert len(requested) == 1


def test_release_refuses_a_response_without_a_version(against_pypi: Setup) -> None:
    module, _ = against_pypi("workflow_dispatch", "refs/heads/main", ["not-a-version"])

    with pytest.raises(module.PypiUnavailableError):
        module.calculate_version()


@pytest.mark.parametrize(
    ("event", "ref", "expected"),
    [
        ("push", "refs/heads/main", ("0.0.0", False, False)),
        ("pull_request", "refs/pull/404/merge", ("0.0.404.dev42", True, False)),
    ],
)
def test_builds_that_publish_nothing_to_pypi_still_run_without_it(
    against_pypi: Setup, event: str, ref: str, expected: tuple[str, bool, bool]
) -> None:
    module, _ = against_pypi(event, ref, [_http_error(503)])

    assert module.calculate_version() == expected
