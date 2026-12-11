"""Which events release to PyPI, which dry-run to TestPyPI, which only build (PIR-877)."""

from __future__ import annotations

import importlib.util
import re
from collections.abc import Callable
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
