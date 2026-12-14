"""The local venv parity check flags what CI installs and the venv lacks (PIR-847).

Every test runs against a fake installed-distribution set and a two-package fake
workspace, so nothing is installed and no network is touched.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from check_dev_env import CheckDevEnv
from devenv.dev_env_parity import DevEnvParity
from devenv.dev_env_plan import DevEnvPlan
from devenv.installed_distribution import InstalledDistribution
from devenv.parity_finding import ParityFinding
from workspace_packages import WorkspacePackages

_CORE = """
[project]
name = "pirn-core"
version = "0.9.0"
dependencies = ["numpy>=1.26"]

[project.optional-dependencies]
heic = ["pillow-heif>=1.3.0"]
http = ["httpx>=0.26"]
dask = ["dask[distributed]>=2024.1"]
modin = ["modin>=0.30; python_version<'3.14'"]
tensorflow = ["tensorflow>=2.21; python_version<'3.14'"]
pytorch = ["torch>=2.0"]
legacy = ["oldlib>=1.0; python_version<'3.0'"]
all-domains = ["pirn-x>=0.9.0,<0.10.0"]
"""
_X = """
[project]
name = "pirn-x"
version = "0.9.0"
dependencies = ["pirn-core>=0.9.0,<0.10.0", "pydantic>=2"]
"""
_ENVIRONMENT = {
    "python_version": "3.12",
    "python_full_version": "3.12.3",
    "sys_platform": "linux",
    "platform_system": "Linux",
    "platform_machine": "x86_64",
    "platform_python_implementation": "CPython",
    "implementation_name": "cpython",
    "implementation_version": "3.12.3",
    "os_name": "posix",
    "platform_release": "",
    "platform_version": "",
}


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    for name, text in (("pirn-core", _CORE), ("pirn-x", _X)):
        (tmp_path / "packages" / name).mkdir(parents=True)
        (tmp_path / "packages" / name / "pyproject.toml").write_text(text, encoding="utf-8")
    return tmp_path


@pytest.fixture
def plan(repo: Path) -> DevEnvPlan:
    return DevEnvPlan(WorkspacePackages(repo), repo, "pirn-core")


def _complete(repo: Path) -> dict[str, InstalledDistribution]:
    """A venv holding everything CI installs for the fake pirn-core."""
    entries = [
        InstalledDistribution(
            "pirn-core", "0.9.0", editable_location=repo / "packages" / "pirn-core"
        ),
        InstalledDistribution("pirn-x", "0.9.0"),
        InstalledDistribution("numpy", "2.1.0"),
        InstalledDistribution("pydantic", "2.9.0"),
        InstalledDistribution("pillow-heif", "1.3.0"),
        InstalledDistribution("httpx", "0.27.0", ("httpcore>=1.0", "h2>=3; extra == 'http2'")),
        InstalledDistribution("httpcore", "1.0.5"),
        InstalledDistribution(
            "dask", "2024.8.0", ("pyyaml>=6", "distributed==2024.8.0; extra == 'distributed'")
        ),
        InstalledDistribution("pyyaml", "6.0.2"),
        InstalledDistribution("distributed", "2024.8.0"),
        InstalledDistribution("modin", "0.30.0"),
        InstalledDistribution("ruff", "0.15.22"),
        InstalledDistribution("pyright", "1.1.411", ("nodeenv>=1.6",)),
        InstalledDistribution("nodeenv", "1.9.1"),
        InstalledDistribution("pytest", "9.1.0", ("packaging",)),
        InstalledDistribution("packaging", "26.0"),
        InstalledDistribution("pytest-asyncio", "1.4.0"),
        InstalledDistribution("pytest-cov", "7.1.0"),
        InstalledDistribution("pytest-timeout", "2.4.0"),
        InstalledDistribution("pytest-xdist", "3.6.0"),
        InstalledDistribution("anyio", "4.6.0"),
    ]
    return {entry.name: entry for entry in entries}


def _parity(
    plan: DevEnvPlan,
    installed: dict[str, InstalledDistribution],
    environment: dict[str, str] | None = None,
) -> DevEnvParity:
    return DevEnvParity(
        WorkspacePackages(plan.package_dir.parents[1]),
        plan.package,
        plan.package_dir,
        plan.requirement_groups(),
        installed,
        environment or _ENVIRONMENT,
    )


class TestComplete:
    def test_a_venv_holding_everything_ci_installs_has_no_findings(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        parity = _parity(plan, _complete(repo))

        assert parity.findings() == []
        assert parity.extraneous() == []

    def test_heavy_extras_are_not_demanded(self, repo: Path, plan: DevEnvPlan) -> None:
        # torch and tensorflow are never installed: they live in Dockerfile.ci-heavy.
        assert {"torch", "tensorflow"}.isdisjoint(_complete(repo))
        assert _parity(plan, _complete(repo)).findings() == []

    def test_a_requirement_whose_marker_excludes_this_python_is_not_demanded(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        installed = _complete(repo)
        del installed["modin"]

        findings = _parity(plan, installed, {**_ENVIRONMENT, "python_version": "3.14"}).findings()

        assert findings == []

    def test_an_unrequested_extra_of_a_dependency_is_not_demanded(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        # httpx[http2] -> h2 is declared but nothing CI installs requests it.
        assert "h2" not in _complete(repo)
        assert _parity(plan, _complete(repo)).findings() == []


class TestGaps:
    def test_a_missing_extra_is_named_with_the_extra_that_declares_it(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        # The PIR-847 shape: no pillow-heif, so pyright could not see the import.
        installed = _complete(repo)
        del installed["pillow-heif"]

        findings = _parity(plan, installed).findings()

        assert findings == [
            ParityFinding(ParityFinding.missing, "pirn-core[heic]", "pillow-heif>=1.3.0")
        ]
        assert findings[0].fatal

    def test_a_missing_dependency_of_an_extra_is_found_transitively(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        installed = _complete(repo)
        del installed["httpcore"]

        (finding,) = _parity(plan, installed).findings()

        assert finding.kind == ParityFinding.missing
        assert finding.origin == "pirn-core[http]"
        assert finding.requirement == "httpcore>=1.0"
        assert finding.chain == ("httpx>=0.26",)

    def test_a_dependency_behind_a_requested_extra_is_demanded(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        installed = _complete(repo)
        del installed["distributed"]

        (finding,) = _parity(plan, installed).findings()

        assert finding.origin == "pirn-core[dask]"
        assert finding.requirement == "distributed==2024.8.0; extra == 'distributed'"

    def test_a_tool_on_the_wrong_version_is_flagged(self, repo: Path, plan: DevEnvPlan) -> None:
        installed = _complete(repo)
        installed["ruff"] = InstalledDistribution("ruff", "0.15.17")

        (finding,) = _parity(plan, installed).findings()

        assert finding.kind == ParityFinding.wrong_version
        assert finding.origin == "lint tools"
        assert finding.requirement == "ruff==0.15.22"
        assert "0.15.17" in finding.detail

    def test_a_missing_ci_tool_is_flagged(self, repo: Path, plan: DevEnvPlan) -> None:
        installed = _complete(repo)
        del installed["pytest-timeout"]

        (finding,) = _parity(plan, installed).findings()

        assert (finding.kind, finding.origin) == (ParityFinding.missing, "test tools")

    def test_the_package_must_be_installed_editable_from_this_checkout(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        installed = _complete(repo)
        installed["pirn-core"] = InstalledDistribution("pirn-core", "0.9.0")

        (finding,) = _parity(plan, installed).findings()

        assert finding.kind == ParityFinding.not_editable

    def test_a_sibling_from_another_build_is_flagged(self, repo: Path, plan: DevEnvPlan) -> None:
        installed = _complete(repo)
        installed["pirn-x"] = InstalledDistribution("pirn-x", "0.8.0")

        kinds = {f.kind for f in _parity(plan, installed).findings()}

        assert ParityFinding.stale_build in kinds

    def test_an_extra_added_to_the_pyproject_since_the_sync_is_a_gap(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        pyproject = repo / "packages" / "pirn-core" / "pyproject.toml"
        pyproject.write_text(
            _CORE.replace("http = [", 'fits = ["astropy>=7.2.0"]\nhttp = ['), encoding="utf-8"
        )
        fresh = DevEnvPlan(WorkspacePackages(repo), repo, "pirn-core")

        findings = _parity(fresh, _complete(repo)).findings()

        assert [(f.origin, f.requirement) for f in findings] == [
            ("pirn-core[fits]", "astropy>=7.2.0")
        ]

    def test_extraneous_distributions_are_listed(self, repo: Path, plan: DevEnvPlan) -> None:
        installed = _complete(repo)
        installed["mutmut"] = InstalledDistribution("mutmut", "3.6.0")
        parity = _parity(plan, installed)

        assert parity.findings() == []
        assert parity.extraneous() == ["mutmut"]


class TestReport:
    def test_the_report_names_the_extra_and_the_ci_image(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        installed = _complete(repo)
        del installed["pillow-heif"]
        parity = _parity(plan, installed)

        report = CheckDevEnv.report(plan, parity.findings(), parity.extraneous(), len(installed))

        assert "does NOT match" in report
        assert "pirn-core[heic]: pillow-heif>=1.3.0" in report
        assert "python3 scripts/sync_dev_env.py pirn-core" in report
        assert "ghcr.io/snoodleboot-io/pirn-ci-pirn-core:py3.12" in report

    def test_the_report_repeats_what_the_sync_could_not_build(
        self, repo: Path, plan: DevEnvPlan
    ) -> None:
        plan.venv_dir.mkdir(parents=True)
        plan.write_record({"heic": "libheif not found"})
        installed = _complete(repo)
        del installed["pillow-heif"]
        parity = _parity(plan, installed)

        report = CheckDevEnv.report(plan, parity.findings(), [], len(installed))

        assert "heic: libheif not found" in report


class TestCli:
    def test_a_package_without_a_venv_fails_and_says_how_to_create_it(
        self, repo: Path, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert CheckDevEnv.main(["pirn-x"], repo) == 1
        assert "python3 scripts/sync_dev_env.py pirn-x" in capsys.readouterr().out

    def test_paths_select_the_packages_they_are_under(self, repo: Path) -> None:
        workspace = WorkspacePackages(repo)
        paths = [
            str(repo / "packages" / "pirn-x" / "pirn_x" / "a.py"),
            str(repo / "docs" / "index.md"),
        ]

        assert CheckDevEnv.packages_for_paths(workspace, paths) == ["pirn-x"]

    def test_paths_outside_every_package_check_nothing(self, repo: Path) -> None:
        assert CheckDevEnv.main(["--paths", str(repo / "docs" / "index.md")], repo) == 0

    def test_an_unknown_package_is_a_usage_error(self, repo: Path) -> None:
        assert CheckDevEnv.main(["pirn-nope"], repo) == 2

    def test_in_venv_refuses_to_run_under_another_interpreter(self, repo: Path) -> None:
        assert CheckDevEnv.main(["--in-venv", "pirn-core"], repo) == 2
