"""``DevEnvPlan`` — what ``packages/<pkg>/.venv`` must hold to match CI, and how to build it."""

from __future__ import annotations

import json
from pathlib import Path
from typing import ClassVar

from workspace_packages import WorkspacePackages


class DevEnvPlan:
    """The local counterpart of one package's CI environment (PIR-847).

    Everything is read from :class:`WorkspacePackages`, the declaration CI itself
    installs from, so there is no second list to drift. The venv is the union of the
    two CI environments a package runs in:

    * ``lint`` — the ``pirn-ci-<pkg>`` image (``Dockerfile.ci`` bakes the package with
      every :meth:`WorkspacePackages.image_extras`), the package editable, this build's
      wheels for its pirn closure, and the pinned ruff and pyright;
    * ``test`` — the same image plus :meth:`WorkspacePackages.companion_requirements`
      and the pytest plugins.

    Workspace distributions other than the package itself are installed from wheels
    built from this checkout, by path, exactly as CI installs them from the per-run
    wheelhouse: by name they could resolve to a published release instead.
    """

    # The `lint` job type-checks in `pirn-ci-<pkg>:py3.12`; the venv defaults to the same
    # minor version so pyright sees the same stdlib and the same wheels.
    default_python: ClassVar[str] = "3.12"
    _image: ClassVar[str] = "ghcr.io/snoodleboot-io/pirn-ci-{package}:py{python}"
    _record_name: ClassVar[str] = "pirn-dev-env.json"
    _venv_name: ClassVar[str] = ".venv"
    _gate_doc: ClassVar[str] = "docs/contributing/local-gate.md"

    def __init__(
        self,
        workspace: WorkspacePackages,
        repo_root: Path,
        package: str,
        python: str | None = None,
    ) -> None:
        if package not in workspace.names():
            raise KeyError(f"unknown workspace package {package!r}; known: {workspace.names()}")
        self._workspace = workspace
        self._repo_root = repo_root
        self.package = package
        self.python = python or self.default_python

    @property
    def package_dir(self) -> Path:
        return self.package_dir_of(self.package)

    def package_dir_of(self, package: str) -> Path:
        return self._repo_root / "packages" / package

    @property
    def venv_dir(self) -> Path:
        return self.package_dir / self._venv_name

    @property
    def venv_python(self) -> Path:
        return self.venv_dir / "bin" / "python"

    @property
    def record_path(self) -> Path:
        """Where the sync records what it installed, including extras it could not build."""
        return self.venv_dir / self._record_name

    @property
    def gate_doc(self) -> str:
        return self._gate_doc

    @property
    def extras(self) -> list[str]:
        return self._workspace.image_extras(self.package)

    @property
    def wheel_distributions(self) -> list[str]:
        """Workspace distributions installed from this checkout's wheels, not editable."""
        return [
            d for d in self._workspace.environment_distributions(self.package) if d != self.package
        ]

    @property
    def companion_requirements(self) -> list[str]:
        return self._workspace.companion_requirements(self.package)

    @property
    def tool_requirements(self) -> list[str]:
        return [
            requirement
            for kind in self._workspace.ci_requirement_kinds()
            for requirement in self._workspace.ci_requirements(kind)
        ]

    def requirement_groups(self) -> list[tuple[str, list[str]]]:
        """Every requirement CI's environment satisfies, grouped by what pulls it in.

        The package's own dependencies come first, then one group per extra, so a gap
        is reported against the extra that declares it.
        """
        groups: list[tuple[str, list[str]]] = [
            (self.package, self._workspace.dependencies(self.package))
        ]
        groups.extend(
            (f"{self.package}[{extra}]", self._workspace.extra_requirements(self.package, extra))
            for extra in self.extras
        )
        groups.extend((requirement, [requirement]) for requirement in self.companion_requirements)
        groups.extend(
            (f"{kind} tools", self._workspace.ci_requirements(kind))
            for kind in self._workspace.ci_requirement_kinds()
        )
        return groups

    def venv_command(self, uv: str, *, clear: bool) -> list[str]:
        command = [uv, "venv", str(self.venv_dir), "--python", self.python]
        if clear:
            command.append("--clear")
        return command

    def build_commands(self, uv: str, wheelhouse: Path) -> list[list[str]]:
        return [
            [uv, "build", str(self.package_dir_of(name)), "--wheel", "-q", "-o", str(wheelhouse)]
            for name in self.wheel_distributions
        ]

    def wheels(self, wheelhouse: Path) -> list[Path]:
        return [self._workspace.wheel(name, wheelhouse) for name in self.wheel_distributions]

    def install_command(
        self, uv: str, wheels: list[Path], extras: list[str], *, exact: bool
    ) -> list[str]:
        """One ``uv pip install`` of the package (with ``extras``), its wheels and tools.

        ``exact`` removes whatever the resolution does not include, so the venv holds
        what CI's install holds and nothing a past sync or a manual install left behind.
        """
        command = [uv, "pip", "install", "--python", str(self.venv_python)]
        if exact:
            command.append("--exact")
        if wheels:
            command.extend(["--find-links", str(wheels[0].parent)])
        for name in self.wheel_distributions:
            command.extend(["--reinstall-package", name])
        command.extend(str(wheel) for wheel in wheels)
        spec = str(self.package_dir)
        if extras:
            spec = f"{spec}[{','.join(extras)}]"
        command.extend(["-e", spec])
        command.extend(self.companion_requirements)
        command.extend(self.tool_requirements)
        return command

    def docker_image(self) -> str:
        return self._image.format(package=self.package, python=self.python)

    def escape_hatch(self) -> str:
        """How to run this package's gate where every extra CI installs is present."""
        return (
            f"run {self.package}'s gate in its CI image, which has every extra baked in: "
            f"`docker run ... {self.docker_image()}` (the full command is in {self._gate_doc})"
        )

    def write_record(self, unbuildable: dict[str, str]) -> None:
        payload = {
            "package": self.package,
            "python": self.python,
            "extras": self.extras,
            "unbuildable_extras": unbuildable,
        }
        self.record_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def read_unbuildable(self) -> dict[str, str]:
        """Extras the last sync could not build on this host, with the reason, if recorded."""
        if not self.record_path.exists():
            return {}
        payload = json.loads(self.record_path.read_text(encoding="utf-8"))
        unbuildable = payload.get("unbuildable_extras", {})
        return {str(extra): str(reason) for extra, reason in unbuildable.items()}
