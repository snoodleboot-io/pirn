#!/usr/bin/env python3
"""Fail when a package's local venv lacks anything CI installs for it (PIR-847).

A local venv that is missing an optional extra does not just skip tests: pyright
cannot type-check an import it cannot resolve, so a venv without ``pillow-heif``
reported 0 errors on code CI rejected. This check compares the distributions
installed in ``packages/<pkg>/.venv`` with what CI's declared install resolves to
(``scripts/workspace_packages.py`` via :class:`devenv.dev_env_plan.DevEnvPlan`):
every extra the ``pirn-ci-<pkg>`` image bakes, the companion extras and the CI
tools, followed transitively through each installed distribution's own
``Requires-Dist``. It never touches the network and takes well under a second.

Usage
-----
``check_dev_env.py PKG [PKG ...]`` / ``--all`` / ``--paths FILE ...``
    ``--paths`` is the pre-commit form: the packages are the ones the files are under.

The launching interpreter needs only the standard library; the comparison itself
re-runs this file with the venv's own interpreter (``--in-venv``), so markers are
evaluated for the venv's Python and ``packaging`` comes from the venv.

Exit status: ``0`` every venv matches; ``1`` a venv is missing, incomplete or holds
a wrong version; ``2`` usage error.
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from importlib.metadata import distributions
from pathlib import Path

from devenv.dev_env_plan import DevEnvPlan
from devenv.installed_distribution import InstalledDistribution
from devenv.parity_finding import ParityFinding
from gatekit.package_root_locator import PackageRootLocator
from workspace_packages import WorkspacePackages


class CheckDevEnv:
    """Command-line entry point (see the module docstring)."""

    @staticmethod
    def _parser() -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
        parser.add_argument("packages", nargs="*", help="workspace packages to check")
        parser.add_argument("--all", action="store_true", help="check every package")
        parser.add_argument(
            "--paths", nargs="+", default=[], help="check the packages these files are under"
        )
        parser.add_argument("--in-venv", action="store_true", help=argparse.SUPPRESS)
        return parser

    @staticmethod
    def packages_for_paths(workspace: WorkspacePackages, paths: list[str]) -> list[str]:
        found: set[str] = set()
        for path in paths:
            root = PackageRootLocator.locate(Path(path))
            if root is not None and root.name in workspace.names():
                found.add(root.name)
        return sorted(found)

    @staticmethod
    def main(argv: list[str] | None = None, repo_root: Path | None = None) -> int:
        args = CheckDevEnv._parser().parse_args(argv)
        root = repo_root or Path(__file__).resolve().parents[1]
        workspace = WorkspacePackages(root)
        if args.all:
            packages = workspace.names()
        else:
            packages = sorted(
                {*args.packages, *CheckDevEnv.packages_for_paths(workspace, args.paths)}
            )
        unknown = sorted(set(packages) - set(workspace.names()))
        if unknown:
            print(f"check_dev_env: unknown package(s) {unknown}; known: {workspace.names()}")
            return 2
        if args.in_venv:
            if len(packages) != 1:
                print("check_dev_env: --in-venv takes exactly one package")
                return 2
            return CheckDevEnv.check_here(DevEnvPlan(workspace, root, packages[0]), workspace)
        if not packages and not args.paths:
            print("check_dev_env: name a package, --all, or --paths FILE ...")
            return 2
        exit_code = 0
        for package in packages:
            exit_code = max(
                exit_code, CheckDevEnv.check(DevEnvPlan(workspace, root, package), root)
            )
        return exit_code

    @staticmethod
    def check(plan: DevEnvPlan, repo_root: Path) -> int:
        """Re-run this file inside ``plan``'s venv, which compares it with CI's install."""
        if not plan.venv_python.exists():
            print(
                f"{plan.package}: no {plan.venv_dir.relative_to(repo_root)} — create it with "
                f"`python3 scripts/sync_dev_env.py {plan.package}`"
            )
            return 1
        command = [str(plan.venv_python), str(Path(__file__).resolve()), "--in-venv", plan.package]
        return subprocess.run(command, check=False).returncode

    @staticmethod
    def check_here(plan: DevEnvPlan, workspace: WorkspacePackages) -> int:
        """Compare THIS interpreter's installed distributions with ``plan``."""
        if Path(sys.prefix).resolve() != plan.venv_dir.resolve():
            print(
                f"check_dev_env: --in-venv must run under {plan.venv_python}, not {sys.executable}"
            )
            return 2
        try:
            # Imported here, not at module top: it needs `packaging`, which the venv has
            # (pytest depends on it) and the stdlib-only launching interpreter may not.
            from packaging.markers import default_environment

            from devenv.dev_env_parity import DevEnvParity
        except ImportError as error:
            print(
                f"{plan.package}: .venv cannot run the parity check ({error}); `packaging` "
                "comes with pytest, so CI's test tools are missing — "
                f"run `python3 scripts/sync_dev_env.py {plan.package}`"
            )
            return 1
        installed: dict[str, InstalledDistribution] = {}
        for distribution in distributions():
            entry = InstalledDistribution.from_metadata(distribution)
            installed.setdefault(entry.name, entry)
        parity = DevEnvParity(
            workspace,
            plan.package,
            plan.package_dir,
            plan.requirement_groups(),
            installed,
            {key: str(value) for key, value in default_environment().items()},
        )
        findings = parity.findings()
        print(CheckDevEnv.report(plan, findings, parity.extraneous(), len(installed)))
        return 1 if any(finding.fatal for finding in findings) else 0

    @staticmethod
    def report(
        plan: DevEnvPlan,
        findings: list[ParityFinding],
        extraneous: list[str],
        installed_count: int,
    ) -> str:
        python = f"{sys.version_info.major}.{sys.version_info.minor}"
        fatal = [finding for finding in findings if finding.fatal]
        lines: list[str] = []
        if not fatal:
            lines.append(
                f"{plan.package}: .venv matches what CI installs "
                f"({len(plan.extras)} extras, {installed_count} distributions, python {python})"
            )
        else:
            lines.append(f"{plan.package}: .venv does NOT match what CI installs:")
            lines.extend(f"  {finding.describe()}" for finding in fatal)
            missing_extras = sorted(
                {f.origin for f in fatal if f.origin.startswith(f"{plan.package}[")}
            )
            if missing_extras:
                lines.append(f"  extras incomplete: {', '.join(missing_extras)}")
            unbuildable = plan.read_unbuildable()
            if unbuildable:
                lines.append("  the last sync could not build these extras on this host:")
                lines.extend(
                    f"    {extra}: {reason}" for extra, reason in sorted(unbuildable.items())
                )
            lines.append(f"  fix: python3 scripts/sync_dev_env.py {plan.package}")
            lines.append(f"  if an extra cannot be built on this host, {plan.escape_hatch()}")
        lines.extend(f"  note: {finding.describe()}" for finding in findings if not finding.fatal)
        if python != plan.default_python:
            lines.append(
                f"  note: this venv runs python {python}; CI type-checks on "
                f"{plan.default_python} and tests on every supported version"
            )
        if extraneous:
            lines.append(
                f"  note: {len(extraneous)} installed distribution(s) CI does not install "
                f"(the sync removes them): {', '.join(extraneous[:10])}"
                + (" ..." if len(extraneous) > 10 else "")
            )
        return "\n".join(lines)


if __name__ == "__main__":
    # Line-buffered, so this script's lines and its subprocesses' interleave in order.
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(CheckDevEnv.main())
