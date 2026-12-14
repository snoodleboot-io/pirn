#!/usr/bin/env python3
"""The workspace's package graph, for CI: affected packages and this build's wheels (PIR-872).

Stdlib only; every answer is read from the packages' own ``pyproject.toml`` files, so
the CI jobs and this script cannot disagree about the dependency graph.

The command-line entry point lives in ``scripts/workspace_packages_cli.py``
(``WorkspacePackagesCli``) — one public class per file — and is dispatched from the
``__main__`` block at the bottom, so ``python3 scripts/workspace_packages.py <subcommand>``
keeps working unchanged for every workflow that invokes it.

Change scopes (PIR-873)
-----------------------
A changed-file list maps to exactly one scope, and no scope ever means "run nothing":

``all-packages``
    An empty diff (push to main / dispatch) or a change under ``.github/`` or
    ``scripts/`` — shared CI tooling, so every package is affected.
``affected-packages``
    At least one ``packages/<pkg>/`` tree changed; the affected set is those packages
    plus every package whose dependency closure contains one of them.
``workspace-only``
    Changes that touch no package tree at all — ``docs/``, ``examples/``,
    ``Dockerfile*``, ``.pre-commit-config.yaml``, any other root-level file. NO package
    is affected, so the per-package matrices legitimately have nothing to fan out over,
    but the workspace-wide gates (import-forwarding, conventions, version-lockstep,
    import-graph, doc-imports, scripts/examples ruff) still run. Before PIR-873 this
    scope was an empty affected list and ``any=false``, which skipped every gate job in
    ``.github/workflows/workspace.yml`` — and a skipped job is not a failure, so the
    aggregator went green with zero checks having run.

What a package's CI environment holds (PIR-847)
-----------------------------------------------
This class is also the one declaration of what CI installs for a package, read by
``Dockerfile.ci``, the ``lint``/``test``/``slow-tests`` jobs of
``.github/workflows/workspace.yml`` and the local ``scripts/sync_dev_env.py`` /
``scripts/check_dev_env.py`` pair, so a local virtualenv can be held to the same set:

* :meth:`image_extras` — what ``Dockerfile.ci`` bakes into ``pirn-ci-<pkg>``: every
  extra but the heavy ML ones. The ``lint`` job type-checks in exactly that image.
* :meth:`test_extras` — the subset the ``test`` job re-installs editable.
* :meth:`companion_requirements` — the pirn-core connector extras a domain's test
  suite exercises (the domain image bakes only the domain's own extras).
* :meth:`ci_requirements` — the pinned linters (``lint``) and the pytest plugins
  (``test``) the jobs add on top.

Before PIR-847 the heavy-extra set was repeated in ``Dockerfile.ci``, the linter pins
in four workflow steps and the companion extras in two ``case`` statements, and
nothing compared a developer's virtualenv with any of them: a local venv without
``pillow-heif`` let pyright pass code CI rejected, because an unresolved import
cannot be type-checked.
"""

from __future__ import annotations

import json
import re
import tomllib
from collections.abc import Iterable
from pathlib import Path
from typing import ClassVar


class WorkspacePackages:
    """The pirn distributions under ``packages/`` and the dependency edges between them."""

    _shared_prefixes: ClassVar[tuple[str, ...]] = (".github/", "scripts/")
    _heavy_extras: ClassVar[frozenset[str]] = frozenset({"pytorch", "tensorflow", "tflite"})
    _requirement_name_pattern: ClassVar[re.Pattern[str]] = re.compile(
        r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)"
    )
    # The three change scopes (see the module docstring). Lowercase private ClassVars,
    # not module-level UPPER_SNAKE constants (python.md).
    _scope_all: ClassVar[str] = "all-packages"
    _scope_affected: ClassVar[str] = "affected-packages"
    _scope_workspace: ClassVar[str] = "workspace-only"
    # What the CI jobs install on top of the per-package image (module docstring).
    # Linters are pinned (PIR-750): an unpinned install silently rolled ruff to 0.16.0,
    # whose markdown code-block formatting reddened `format --check` with no source
    # change, and a new pyright release can add checks that redden an unrelated PR.
    # The pytest plugins are deliberately unpinned, as they always were in CI.
    _ci_requirements: ClassVar[dict[str, tuple[str, ...]]] = {
        "lint": ("ruff==0.15.22", "pyright==1.1.411"),
        "test": (
            "pytest",
            "pytest-asyncio",
            "pytest-cov",
            "pytest-timeout",
            "pytest-xdist",
            "anyio",
        ),
    }
    # pirn-core connector extras some domain test suites exercise: the per-package image
    # bakes only that domain's own extras, not core's.
    _companion_requirements: ClassVar[dict[str, tuple[str, ...]]] = {
        "pirn-data": ("pirn-core[sqlite]",),
        "pirn-agents": ("pirn-core[http]",),
    }

    def __init__(self, repo_root: Path) -> None:
        self._projects: dict[str, dict[str, object]] = {}
        for pyproject in sorted((repo_root / "packages").glob("*/pyproject.toml")):
            project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
            self._projects[str(project["name"])] = project

    @classmethod
    def _requirement_name(cls, requirement: str) -> str:
        match = cls._requirement_name_pattern.match(requirement)
        if match is None:
            raise ValueError(f"unparseable requirement: {requirement!r}")
        return re.sub(r"[-_.]+", "-", match.group(1)).lower()

    def names(self) -> list[str]:
        return sorted(self._projects)

    def _require(self, package: str) -> dict[str, object]:
        if package not in self._projects:
            raise KeyError(f"unknown workspace package {package!r}; known: {self.names()}")
        return self._projects[package]

    def pirn_dependencies(self, package: str) -> list[str]:
        """Direct hard dependencies of ``package`` that are workspace packages."""
        names = (self._requirement_name(r) for r in self.dependencies(package))
        return sorted(name for name in names if name in self._projects)

    def closure(self, package: str, *, include_self: bool = True) -> list[str]:
        seen: set[str] = set()
        stack = [package]
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            stack.extend(self.pirn_dependencies(current))
        if not include_self:
            seen.discard(package)
        return sorted(seen)

    def version(self, package: str) -> str:
        return str(self._require(package)["version"])

    def _optional(self, package: str) -> dict[str, list[str]]:
        optional = self._require(package).get("optional-dependencies", {})
        assert isinstance(optional, dict)
        return {str(extra): [str(r) for r in reqs] for extra, reqs in optional.items()}

    def dependencies(self, package: str) -> list[str]:
        """``package``'s hard requirements, verbatim from its ``pyproject.toml``."""
        requirements = self._require(package).get("dependencies", [])
        assert isinstance(requirements, list)
        return [str(r) for r in requirements]

    def extra_requirements(self, package: str, extra: str) -> list[str]:
        """The requirements ``package[extra]`` adds, verbatim from its ``pyproject.toml``."""
        optional = self._optional(package)
        if extra not in optional:
            raise KeyError(f"{package} declares no extra {extra!r}; known: {sorted(optional)}")
        return optional[extra]

    def image_extras(self, package: str) -> list[str]:
        """The extras ``Dockerfile.ci`` bakes into ``pirn-ci-<package>``: all but heavy ML."""
        return [extra for extra in self._optional(package) if extra not in self._heavy_extras]

    def test_extras(self, package: str) -> list[str]:
        """:meth:`image_extras` minus any extra that pulls another pirn distribution.

        The ``test`` job installs these editable; a pirn-pulling extra (core's
        ``all-domains``) would resolve that distribution from the index, not this build.
        """
        return [
            extra
            for extra in self.image_extras(package)
            if not self.extra_pirn_distributions(package, extra)
        ]

    def extra_pirn_distributions(self, package: str, extra: str) -> list[str]:
        """The workspace distributions ``package[extra]`` names directly."""
        names = (self._requirement_name(r) for r in self.extra_requirements(package, extra))
        return sorted({name for name in names if name in self._projects})

    def companion_requirements(self, package: str) -> list[str]:
        """Other packages' extras the ``test`` job installs next to ``package``."""
        self._require(package)
        return list(self._companion_requirements.get(package, ()))

    def ci_requirements(self, kind: str) -> list[str]:
        """The tool requirements a CI job of ``kind`` (``lint`` or ``test``) installs."""
        if kind not in self._ci_requirements:
            raise KeyError(
                f"unknown CI requirement set {kind!r}; known: {sorted(self._ci_requirements)}"
            )
        return list(self._ci_requirements[kind])

    def ci_requirement_kinds(self) -> list[str]:
        return sorted(self._ci_requirements)

    def environment_distributions(self, package: str) -> list[str]:
        """Every workspace distribution installed in ``package``'s CI environment.

        Its own dependency closure, plus whatever its image extras and companion
        requirements pull (pirn-core's image bakes ``all-domains``, so every domain is
        installed next to it), each with its own closure.
        """
        roots = [package]
        for extra in self.image_extras(package):
            roots.extend(self.extra_pirn_distributions(package, extra))
        roots.extend(self._requirement_name(r) for r in self.companion_requirements(package))
        found: set[str] = set()
        for root in roots:
            found.update(self.closure(root))
        return sorted(found)

    def wheel(self, package: str, dist: Path) -> Path:
        """This build's one wheel for ``package`` in ``dist``."""
        stem = package.replace("-", "_")
        version = self.version(package)
        found = sorted(dist.glob(f"{stem}-{version}-*.whl"))
        if len(found) != 1:
            raise FileNotFoundError(
                f"expected exactly one {stem}-{version}-*.whl in {dist}, found {found}"
            )
        return found[0]

    @classmethod
    def touched_packages(cls, changed: Iterable[str]) -> set[str]:
        touched: set[str] = set()
        for path in changed:
            parts = path.strip().split("/")
            if len(parts) > 2 and parts[0] == "packages":
                touched.add(parts[1])
        return touched

    @staticmethod
    def _paths(changed: Iterable[str]) -> list[str]:
        return [path.strip() for path in changed if path.strip()]

    def scope(self, changed: Iterable[str]) -> str:
        """Which of the three change scopes this diff falls into (module docstring)."""
        paths = self._paths(changed)
        if not paths or any(path.startswith(self._shared_prefixes) for path in paths):
            return self._scope_all
        if self.touched_packages(paths) & set(self._projects):
            return self._scope_affected
        return self._scope_workspace

    def affected(self, changed: Iterable[str]) -> list[str]:
        """The packages this diff affects — EMPTY only for the ``workspace-only`` scope.

        An empty list never means "run nothing": read it together with :meth:`scope`
        (or the ``workspace_only`` key of :meth:`change_outputs`), which says the
        workspace-wide gates must still run.
        """
        paths = self._paths(changed)
        if self.scope(paths) == self._scope_all:
            return self.names()
        touched = self.touched_packages(paths) & set(self._projects)
        return sorted(package for package in self._projects if set(self.closure(package)) & touched)

    def change_outputs(self, changed: Iterable[str]) -> dict[str, str]:
        """The ``$GITHUB_OUTPUT`` keys the ``changes`` job publishes for this diff.

        ``packages``/``any`` gate ONLY the per-package matrices. ``scope`` and
        ``workspace_only`` make the docs/examples/root-tooling case explicit, so the
        workspace-wide gates are never keyed off an empty package list.
        """
        scope = self.scope(changed)
        packages = self.affected(changed)
        return {
            "packages": json.dumps(packages),
            "any": "true" if packages else "false",
            "workspace_only": "true" if scope == self._scope_workspace else "false",
            "scope": scope,
        }

    def closure_wheels(self, package: str, dist: Path, *, include_self: bool = True) -> list[Path]:
        return [self.wheel(name, dist) for name in self.closure(package, include_self=include_self)]


if __name__ == "__main__":
    import sys

    # Imported here, not at module top: `workspace_packages_cli` imports THIS module, so
    # a top-level import would be a cycle. Running `python3 scripts/workspace_packages.py`
    # puts `scripts/` on sys.path[0], which is what makes this resolve.
    from workspace_packages_cli import WorkspacePackagesCli

    sys.exit(WorkspacePackagesCli.main())
