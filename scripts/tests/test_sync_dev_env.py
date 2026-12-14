"""The local venv sync installs what CI installs, from the same declaration (PIR-847).

The plan is checked against the real workspace; the sync runs against a fake
workspace with a fake command runner, so nothing is installed or downloaded.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from devenv.dev_env_plan import DevEnvPlan
from sync_dev_env import SyncDevEnv
from workspace_packages import WorkspacePackages

_REPO = Path(__file__).resolve().parents[2]
_DOMAINS = ["pirn-agents", "pirn-data", "pirn-health", "pirn-ml", "pirn-oilgas", "pirn-signal"]


def _plan(package: str) -> DevEnvPlan:
    return DevEnvPlan(WorkspacePackages(_REPO), _REPO, package)


class TestPlan:
    def test_core_gets_every_image_extra_and_no_heavy_one(self) -> None:
        plan = _plan("pirn-core")

        assert plan.extras == WorkspacePackages(_REPO).image_extras("pirn-core")
        assert {"heic", "valkey", "http", "geopackage", "all-domains"} <= set(plan.extras)
        assert {"pytorch", "tensorflow", "tflite"}.isdisjoint(plan.extras)

    def test_core_installs_every_domain_from_this_checkouts_wheels(self) -> None:
        # pirn-ci-pirn-core bakes `all-domains`, so CI's core env holds every domain.
        assert _plan("pirn-core").wheel_distributions == _DOMAINS

    def test_a_domain_installs_its_closure_from_wheels(self) -> None:
        assert _plan("pirn-ml").wheel_distributions == ["pirn-core", "pirn-data"]
        assert _plan("pirn-signal").wheel_distributions == ["pirn-core"]

    def test_the_install_command_mirrors_the_ci_jobs(self, tmp_path: Path) -> None:
        plan = _plan("pirn-agents")
        wheel = tmp_path / "pirn_core-0.9.0-py3-none-any.whl"

        command = plan.install_command("uv", [wheel], ["web", "mcp"], exact=True)

        assert command[:5] == ["uv", "pip", "install", "--python", str(plan.venv_python)]
        assert "--exact" in command
        assert command[command.index("--find-links") + 1] == str(tmp_path)
        assert command[command.index("--reinstall-package") + 1] == "pirn-core"
        assert str(wheel) in command
        assert command[command.index("-e") + 1] == f"{plan.package_dir}[web,mcp]"
        workspace = WorkspacePackages(_REPO)
        for requirement in (
            *workspace.companion_requirements("pirn-agents"),
            *workspace.ci_requirements("lint"),
            *workspace.ci_requirements("test"),
        ):
            assert requirement in command
        assert "pirn-core[http]" in command

    def test_the_venv_is_the_packages_own(self) -> None:
        plan = _plan("pirn-core")

        assert plan.venv_dir == _REPO / "packages" / "pirn-core" / ".venv"
        assert plan.python == DevEnvPlan.default_python

    def test_the_default_python_is_the_one_the_lint_job_type_checks_on(self) -> None:
        text = (_REPO / ".github/workflows/workspace.yml").read_text(encoding="utf-8")
        lint = text[text.index("\n  lint:") : text.index("\n  test:")]

        assert f"pirn-ci-${{{{ matrix.package }}}}:py{DevEnvPlan.default_python}" in lint

    def test_every_requirement_group_comes_from_the_declaration(self) -> None:
        plan = _plan("pirn-data")
        origins = [origin for origin, _ in plan.requirement_groups()]

        assert origins[0] == "pirn-data"
        assert "pirn-data[polars]" in origins
        assert "pirn-core[sqlite]" in origins
        assert origins[-2:] == ["lint tools", "test tools"]

    def test_every_package_pyright_reads_the_packages_own_venv(self) -> None:
        for pyproject in sorted((_REPO / "packages").glob("*/pyproject.toml")):
            text = pyproject.read_text(encoding="utf-8")
            assert re.search(r'^venvPath = "\."$', text, re.MULTILINE), pyproject
            assert re.search(r'^venv = "\.venv"$', text, re.MULTILINE), pyproject


_CORE = """
[project]
name = "pirn-core"
version = "0.9.0"
dependencies = []

[project.optional-dependencies]
heic = ["pillow-heif>=1.3.0"]
geopackage = ["fiona>=1.10.1"]
"""
_X = """
[project]
name = "pirn-x"
version = "0.9.0"
dependencies = ["pirn-core>=0.9.0,<0.10.0"]
"""


class _FakeUv:
    """Records every command; ``uv pip install`` fails when it names a broken extra."""

    def __init__(self, broken: set[str]) -> None:
        self.broken = broken
        self.commands: list[list[str]] = []

    def __call__(self, command: list[str]) -> subprocess.CompletedProcess[str]:
        self.commands.append(command)
        if command[1] == "venv":
            venv = Path(command[2])
            venv.mkdir(parents=True, exist_ok=True)
            (venv / "pyvenv.cfg").write_text("version_info = 3.12.3\n", encoding="utf-8")
        elif command[1] == "build":
            name = Path(command[2]).name.replace("-", "_")
            out = Path(command[command.index("-o") + 1])
            (out / f"{name}-0.9.0-py3-none-any.whl").write_text("", encoding="utf-8")
        elif command[1] == "pip":
            spec = command[command.index("-e") + 1]
            extras = set(spec.partition("[")[2].rstrip("]").split(",")) - {""}
            if extras & self.broken:
                return subprocess.CompletedProcess(command, 1, "", "error: gdal-config not found")
        return subprocess.CompletedProcess(command, 0, "", "")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in (("pirn-core", _CORE), ("pirn-x", _X)):
        (tmp_path / "packages" / name).mkdir(parents=True)
        (tmp_path / "packages" / name / "pyproject.toml").write_text(text, encoding="utf-8")
    return tmp_path


def _sync(repo: Path, package: str, uv: _FakeUv, *, recreate: bool = False) -> int:
    workspace = WorkspacePackages(repo)
    syncer = SyncDevEnv(workspace, repo, "uv", runner=uv, checker=lambda _plan: 0)
    return syncer.sync(DevEnvPlan(workspace, repo, package), recreate=recreate)


class TestSync:
    def test_a_clean_sync_creates_the_venv_and_installs_everything_exactly(
        self, repo: Path
    ) -> None:
        uv = _FakeUv(broken=set())

        assert _sync(repo, "pirn-x", uv) == 0

        venv, build, install = uv.commands[0], uv.commands[1], uv.commands[2]
        assert venv[:2] == ["uv", "venv"] and "--clear" not in venv
        assert build[:2] == ["uv", "build"] and build[2].endswith("pirn-core")
        assert "--exact" in install
        assert any(arg.endswith("pirn_core-0.9.0-py3-none-any.whl") for arg in install)
        plan = DevEnvPlan(WorkspacePackages(repo), repo, "pirn-x")
        assert plan.read_unbuildable() == {}

    def test_an_extra_that_cannot_build_is_named_recorded_and_fails_the_sync(
        self, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        uv = _FakeUv(broken={"geopackage"})

        assert _sync(repo, "pirn-core", uv) == 1

        out = capsys.readouterr().out
        assert "pirn-core[geopackage]: error: gdal-config not found" in out
        assert "ghcr.io/snoodleboot-io/pirn-ci-pirn-core:py3.12" in out
        assert "docs/contributing/local-gate.md" in out
        plan = DevEnvPlan(WorkspacePackages(repo), repo, "pirn-core")
        assert set(plan.read_unbuildable()) == {"geopackage"}
        record = json.loads(plan.record_path.read_text(encoding="utf-8"))
        assert record["extras"] == ["heic", "geopackage"]
        # The venv still gets every extra that does build, installed exactly.
        final = uv.commands[-1]
        assert "--exact" in final
        assert final[final.index("-e") + 1].endswith("pirn-core[heic]")

    def test_a_venv_on_another_python_is_not_replaced_without_recreate(
        self, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        venv = repo / "packages" / "pirn-x" / ".venv"
        venv.mkdir()
        (venv / "pyvenv.cfg").write_text("version_info = 3.11.9\n", encoding="utf-8")
        uv = _FakeUv(broken=set())

        assert _sync(repo, "pirn-x", uv) == 2
        assert uv.commands == []
        assert "--recreate" in capsys.readouterr().out

        assert _sync(repo, "pirn-x", uv, recreate=True) == 0
        assert "--clear" in uv.commands[0]

    def test_a_parity_failure_after_install_fails_the_sync(self, repo: Path) -> None:
        workspace = WorkspacePackages(repo)
        syncer = SyncDevEnv(workspace, repo, "uv", runner=_FakeUv(set()), checker=lambda _p: 1)

        assert syncer.sync(DevEnvPlan(workspace, repo, "pirn-x"), recreate=False) == 1

    def test_no_package_is_a_usage_error(self, repo: Path) -> None:
        assert SyncDevEnv.main([], repo) == 2
        assert SyncDevEnv.main(["pirn-nope"], repo) == 2
