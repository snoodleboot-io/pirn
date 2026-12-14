#!/usr/bin/env python3
"""Pre-commit wrapper: run ``pyright`` once per package a commit touches (PIR-856).

The local ``pyright`` hook used to run bare ``pyright`` (``pass_filenames: false``)
from the repo root, which has no ``pyproject.toml`` of its own — there is no
shared root config in this monorepo, only one per package. That invocation
resolved no project and was effectively a no-op alongside the ``files: ^pirn/``
trigger pattern that also never matched this repo's ``packages/<dist>/<import_pkg>/``
layout. This wrapper takes the staged files pre-commit hands it, determines the
unique ``packages/<dist>/`` directories they live under, and runs
``pyright`` from inside each one — matching how CI and the documented local gate
invoke it (``cd packages/<pkg> && pyright``), so ``venvPath``/``venv``/``include``
resolve correctly from that package's own config.

CLI contract
------------
``precommit_pyright.py <file>...`` — a file outside any ``packages/<dist>/`` is
reported and skipped. Exit code is the worst exit code across all packages run.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import ClassVar

from gatekit.package_root_locator import PackageRootLocator


class PrecommitPyright:
    """Run ``pyright`` from inside every workspace package the staged files touch."""

    # Each package's pyright resolves imports against `packages/<pkg>/.venv` (its
    # `[tool.pyright]` venv, PIR-847), and that venv carries CI's pinned pyright.
    _venv_tool: ClassVar[Path] = Path(".venv") / "bin" / "pyright"

    @staticmethod
    def pyright_for(root: Path) -> str:
        """The package venv's pyright when it exists, else whichever is on ``PATH``."""
        executable = root / PrecommitPyright._venv_tool
        return str(executable) if executable.exists() else "pyright"

    @staticmethod
    def unique_package_roots(files: list[str]) -> tuple[list[Path], list[str]]:
        """Every distinct package root among *files*, plus any files outside one."""
        roots: list[Path] = []
        unmatched: list[str] = []
        seen: set[Path] = set()
        for name in files:
            root = PackageRootLocator.locate(Path(name))
            if root is None:
                unmatched.append(name)
            elif root not in seen:
                seen.add(root)
                roots.append(root)
        return roots, unmatched

    @staticmethod
    def main(argv: list[str]) -> int:
        """Run pyright per package root in *argv*; return the worst exit code."""
        if not argv:
            print("usage: precommit_pyright.py <file>...", file=sys.stderr)
            return 2

        roots, unmatched = PrecommitPyright.unique_package_roots(argv)
        for name in unmatched:
            print(
                f"precommit_pyright.py: {name} is not under packages/<dist>/ — skipping",
                file=sys.stderr,
            )

        exit_code = 0
        for root in sorted(roots):
            result = subprocess.run([PrecommitPyright.pyright_for(root)], cwd=root)
            exit_code = exit_code or result.returncode

        return exit_code


if __name__ == "__main__":
    sys.exit(PrecommitPyright.main(sys.argv[1:]))
