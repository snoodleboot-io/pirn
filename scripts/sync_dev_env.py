#!/usr/bin/env python3
"""Create or update ``packages/<pkg>/.venv`` with exactly what CI installs (PIR-847).

What gets installed is :class:`devenv.dev_env_plan.DevEnvPlan`, read from the same
declaration CI installs from (``scripts/workspace_packages.py``): the package
editable with every extra the ``pirn-ci-<pkg>`` image bakes, this checkout's wheels
for every other pirn distribution in that environment, the companion extras the
``test`` job adds, the pinned ruff and pyright and the pytest plugins. The install is
``--exact``, so whatever a previous sync or a manual ``pip install`` left behind is
removed. Afterwards it runs ``scripts/check_dev_env.py`` on the result.

Extras this host cannot build
-----------------------------
Some extras need system libraries CI's image carries. When the full install fails,
the sync installs the package without extras, then tries each extra on its own,
and names every extra that fails with the tail of the error. The venv keeps every
extra that did build, the failures are recorded in ``.venv/pirn-dev-env.json`` (the
parity check repeats them), and the sync exits 1 and points at the CI image: an
extra that cannot be built here is a gap in the local gate, never a silent skip.

Usage
-----
``sync_dev_env.py PKG [PKG ...] | --all [--python 3.12] [--recreate]``

Exit status: ``0`` the venv matches CI; ``1`` it does not (extras that could not be
built, or a parity finding); ``2`` the sync itself could not run (no ``uv``, a
failed wheel build, an existing venv on another Python without ``--recreate``).
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import ClassVar

from check_dev_env import CheckDevEnv
from devenv.dev_env_plan import DevEnvPlan
from workspace_packages import WorkspacePackages


class SyncDevEnv:
    """Build one package's local venv from :class:`DevEnvPlan` (module docstring)."""

    _tail_lines: ClassVar[int] = 6

    def __init__(
        self,
        workspace: WorkspacePackages,
        repo_root: Path,
        uv: str,
        runner: Callable[[list[str]], subprocess.CompletedProcess[str]] | None = None,
        checker: Callable[[DevEnvPlan], int] | None = None,
    ) -> None:
        self._workspace = workspace
        self._repo_root = repo_root
        self._uv = uv
        self._runner = runner or self._run
        self._checker = checker or (lambda plan: CheckDevEnv.check(plan, repo_root))

    @staticmethod
    def _run(command: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(command, capture_output=True, text=True, check=False)

    @classmethod
    def tail(cls, result: subprocess.CompletedProcess[str]) -> str:
        """The last lines of a failed command's output — uv puts the cause there."""
        text = (result.stderr or "") + (result.stdout or "")
        lines = [line.strip() for line in text.strip().splitlines() if line.strip()]
        return " | ".join(lines[-cls._tail_lines :]) or f"exit code {result.returncode}"

    @staticmethod
    def venv_python_version(plan: DevEnvPlan) -> str | None:
        """``major.minor`` of an existing venv, from its ``pyvenv.cfg``."""
        config = plan.venv_dir / "pyvenv.cfg"
        if not config.exists():
            return None
        for line in config.read_text(encoding="utf-8").splitlines():
            key, _, value = line.partition("=")
            if key.strip() in ("version_info", "version"):
                return ".".join(value.strip().split(".")[:2])
        return None

    def sync(self, plan: DevEnvPlan, *, recreate: bool) -> int:
        print(f"{plan.package}: syncing {plan.venv_dir} (python {plan.python})")
        existing = self.venv_python_version(plan)
        if existing is not None and existing != plan.python and not recreate:
            print(
                f"{plan.package}: {plan.venv_dir} runs python {existing}, not {plan.python}; "
                "re-run with --recreate to replace it"
            )
            return 2
        if existing is None or recreate:
            result = self._runner(plan.venv_command(self._uv, clear=recreate))
            if result.returncode != 0:
                print(f"{plan.package}: could not create the venv: {self.tail(result)}")
                return 2
        with tempfile.TemporaryDirectory(prefix="pirn-dev-env-") as scratch:
            wheelhouse = Path(scratch)
            for command in plan.build_commands(self._uv, wheelhouse):
                result = self._runner(command)
                if result.returncode != 0:
                    print(f"{plan.package}: wheel build failed ({command[2]}): {self.tail(result)}")
                    return 2
            wheels = plan.wheels(wheelhouse) if plan.wheel_distributions else []
            unbuildable = self._install(plan, wheels)
        if unbuildable is None:
            return 2
        plan.write_record(unbuildable)
        self._warm_pyright(plan)
        parity = self._checker(plan)
        if unbuildable:
            print(
                f"{plan.package}: {len(unbuildable)} extra(s) could not be built on this host, "
                f"so this venv does NOT match CI: {', '.join(sorted(unbuildable))}"
            )
            for extra, reason in sorted(unbuildable.items()):
                print(f"  {plan.package}[{extra}]: {reason}")
            print(f"  {plan.escape_hatch()}")
            return 1
        return 1 if parity else 0

    def _install(self, plan: DevEnvPlan, wheels: list[Path]) -> dict[str, str] | None:
        """Install everything; on failure, find the extras that fail. ``None``: hard failure."""
        print(
            f"{plan.package}: installing {len(plan.extras)} extras, {len(wheels)} wheels, CI tools"
        )
        result = self._runner(plan.install_command(self._uv, wheels, plan.extras, exact=True))
        if result.returncode == 0:
            return {}
        print(f"{plan.package}: the full install failed; finding which extras cannot be built")
        print(f"  {self.tail(result)}")
        base = self._runner(plan.install_command(self._uv, wheels, [], exact=True))
        if base.returncode != 0:
            print(f"{plan.package}: even the install without extras failed: {self.tail(base)}")
            return None
        unbuildable: dict[str, str] = {}
        for extra in plan.extras:
            probe = self._runner(plan.install_command(self._uv, wheels, [extra], exact=False))
            if probe.returncode != 0:
                unbuildable[extra] = self.tail(probe)
                print(f"  {plan.package}[{extra}]: cannot be installed here")
        buildable = [extra for extra in plan.extras if extra not in unbuildable]
        final = self._runner(plan.install_command(self._uv, wheels, buildable, exact=True))
        if final.returncode != 0:
            print(
                f"{plan.package}: the install of every buildable extra failed: {self.tail(final)}"
            )
            return None
        return unbuildable

    def _warm_pyright(self, plan: DevEnvPlan) -> None:
        """Run pyright once, so its first-use download happens now and not offline later."""
        pyright = plan.venv_dir / "bin" / "pyright"
        if not pyright.exists():
            return
        result = self._runner([str(pyright), "--version"])
        if result.returncode != 0:
            print(f"{plan.package}: note: `pyright --version` failed: {self.tail(result)}")

    @staticmethod
    def _parser() -> argparse.ArgumentParser:
        parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
        parser.add_argument("packages", nargs="*", help="workspace packages to sync")
        parser.add_argument("--all", action="store_true", help="sync every package")
        parser.add_argument(
            "--python",
            default=DevEnvPlan.default_python,
            help=f"venv Python (default {DevEnvPlan.default_python}, the lint job's image)",
        )
        parser.add_argument(
            "--recreate", action="store_true", help="delete and recreate the venv first"
        )
        return parser

    @staticmethod
    def main(argv: list[str] | None = None, repo_root: Path | None = None) -> int:
        args = SyncDevEnv._parser().parse_args(argv)
        root = repo_root or Path(__file__).resolve().parents[1]
        workspace = WorkspacePackages(root)
        packages = workspace.names() if args.all else list(args.packages)
        if not packages:
            print("sync_dev_env: name a package or pass --all")
            return 2
        unknown = sorted(set(packages) - set(workspace.names()))
        if unknown:
            print(f"sync_dev_env: unknown package(s) {unknown}; known: {workspace.names()}")
            return 2
        uv = shutil.which("uv")
        if uv is None:
            print(
                "sync_dev_env: `uv` is required (CI installs with uv): https://docs.astral.sh/uv/"
            )
            return 2
        syncer = SyncDevEnv(workspace, root, uv)
        exit_code = 0
        for package in packages:
            plan = DevEnvPlan(workspace, root, package, args.python)
            exit_code = max(exit_code, syncer.sync(plan, recreate=args.recreate))
        return exit_code


if __name__ == "__main__":
    # Line-buffered, so this script's lines and its subprocesses' interleave in order.
    sys.stdout.reconfigure(line_buffering=True)
    sys.exit(SyncDevEnv.main())
