"""``DevEnvParity`` — compare a venv's installed distributions with what CI installs.

Imports ``packaging``, so it runs inside the venv being checked (``check_dev_env.py``
re-invokes itself there): every venv that matches CI has it, because pytest depends on
it. The host interpreter that launches the check needs only the standard library.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping
from pathlib import Path

from packaging.markers import Marker
from packaging.requirements import InvalidRequirement, Requirement
from packaging.version import InvalidVersion, Version

from devenv.installed_distribution import InstalledDistribution
from devenv.parity_finding import ParityFinding
from workspace_packages import WorkspacePackages


class DevEnvParity:
    """Walk CI's requirements through a venv's installed set and report every gap.

    Offline by construction: the walk reads the workspace ``pyproject.toml`` files for
    pirn distributions (so an extra added since the last sync is a gap at once) and
    the installed ``Requires-Dist`` metadata for everything else. Markers are evaluated
    for the venv's own interpreter, so a ``python_version < '3.14'`` requirement is not
    demanded of a 3.14 venv.
    """

    def __init__(
        self,
        workspace: WorkspacePackages,
        package: str,
        package_dir: Path,
        groups: list[tuple[str, list[str]]],
        installed: Mapping[str, InstalledDistribution],
        environment: Mapping[str, str],
    ) -> None:
        self._workspace = workspace
        self._package = package
        self._package_dir = package_dir
        self._groups = groups
        self._installed = installed
        self._environment = dict(environment)
        self._reached: set[str] = set()
        self._expanded: set[tuple[str, str]] = set()
        self._checked_builds: set[str] = set()

    def findings(self) -> list[ParityFinding]:
        """Every requirement CI's install satisfies and this venv does not."""
        self._reached.clear()
        self._expanded.clear()
        self._checked_builds.clear()
        findings = self._root_findings()
        for origin, requirements in self._groups:
            findings.extend(self._walk(origin, requirements))
        unique: dict[tuple[str, str], ParityFinding] = {}
        for finding in findings:
            # A gap reached from several places is reported once, against the first
            # origin that reaches it: the package's own dependencies come first.
            unique.setdefault((finding.kind, finding.requirement), finding)
        return list(unique.values())

    def extraneous(self) -> list[str]:
        """Installed distributions nothing CI installs pulls in (call after :meth:`findings`)."""
        return sorted(set(self._installed) - self._reached)

    def _root_findings(self) -> list[ParityFinding]:
        # The package's own requirements are the groups themselves, so it is never
        # expanded again when a sibling that depends on it (all-domains) reaches it.
        self._expanded.add((self._package, ""))
        self._expanded.update(
            (self._package, e) for e in self._workspace.image_extras(self._package)
        )
        root = self._installed.get(self._package)
        if root is None:
            return [ParityFinding(ParityFinding.missing, self._package, self._package)]
        self._reached.add(self._package)
        findings = self._build_findings(self._package, self._package, root, ())
        location = root.editable_location
        if location is None or location.resolve() != self._package_dir.resolve():
            where = "a non-editable install" if location is None else f"an editable of {location}"
            findings.append(
                ParityFinding(
                    ParityFinding.not_editable,
                    self._package,
                    self._package,
                    f"CI installs {self._package_dir} editable; this venv has {where}",
                )
            )
        return findings

    def _walk(self, origin: str, requirements: list[str]) -> list[ParityFinding]:
        findings: list[ParityFinding] = []
        # (requirement, chain from the origin, the extra its marker is evaluated under)
        queue: deque[tuple[str, tuple[str, ...], str]] = deque((r, (), "") for r in requirements)
        while queue:
            text, chain, context = queue.popleft()
            try:
                requirement = Requirement(text)
            except InvalidRequirement as error:
                findings.append(
                    ParityFinding(ParityFinding.unparseable, origin, text, str(error), chain)
                )
                continue
            if requirement.marker is not None and not self._applies(requirement.marker, context):
                continue
            name = InstalledDistribution.canonical(requirement.name)
            installed = self._installed.get(name)
            if installed is None:
                findings.append(ParityFinding(ParityFinding.missing, origin, text, "", chain))
                continue
            self._reached.add(name)
            finding = self._version_finding(origin, text, requirement, installed, chain)
            if finding is not None:
                findings.append(finding)
            if name in self._workspace.names():
                findings.extend(self._build_findings(origin, name, installed, chain))
            child_chain = (*chain, text)
            for extra in (
                "",
                *sorted(InstalledDistribution.canonical(e) for e in requirement.extras),
            ):
                if (name, extra) in self._expanded:
                    continue
                self._expanded.add((name, extra))
                for child in self._requires(name, installed, extra, origin, child_chain, findings):
                    queue.append((child, child_chain, extra))
        return findings

    def _applies(self, marker: Marker, extra: str) -> bool:
        return marker.evaluate({**self._environment, "extra": extra})

    @staticmethod
    def _version_finding(
        origin: str,
        text: str,
        requirement: Requirement,
        installed: InstalledDistribution,
        chain: tuple[str, ...],
    ) -> ParityFinding | None:
        if not requirement.specifier:
            return None
        try:
            satisfied = requirement.specifier.contains(Version(installed.version), prereleases=True)
        except InvalidVersion:
            satisfied = False
        if satisfied:
            return None
        return ParityFinding(
            ParityFinding.wrong_version, origin, text, f"installed {installed.version}", chain
        )

    def _build_findings(
        self, origin: str, name: str, installed: InstalledDistribution, chain: tuple[str, ...]
    ) -> list[ParityFinding]:
        """A workspace distribution must be this checkout's version, not a release."""
        if name in self._checked_builds:
            return []
        self._checked_builds.add(name)
        expected = self._workspace.version(name)
        if installed.version == expected:
            return []
        return [
            ParityFinding(
                ParityFinding.stale_build,
                origin,
                name,
                f"installed {installed.version}, this checkout builds {expected}",
                chain,
            )
        ]

    def _requires(
        self,
        name: str,
        installed: InstalledDistribution,
        extra: str,
        origin: str,
        chain: tuple[str, ...],
        findings: list[ParityFinding],
    ) -> list[str]:
        """What ``name`` (or its ``extra``) requires, from the source CI installs it from."""
        if name in self._workspace.names():
            # Workspace distributions come from this checkout, so their pyproject is the
            # truth — the installed metadata is only as new as the last sync.
            if not extra:
                return self._workspace.dependencies(name)
            try:
                return self._workspace.extra_requirements(name, extra)
            except KeyError:
                findings.append(
                    ParityFinding(
                        ParityFinding.missing, origin, f"{name}[{extra}]", "no such extra", chain
                    )
                )
                return []
        selected: list[str] = []
        for text in installed.requires:
            try:
                marker = Requirement(text).marker
            except InvalidRequirement as error:
                findings.append(
                    ParityFinding(ParityFinding.unparseable, origin, text, str(error), chain)
                )
                continue
            if not extra:
                if marker is None or self._applies(marker, ""):
                    selected.append(text)
            elif (
                marker is not None
                and self._applies(marker, extra)
                and not self._applies(marker, "")
            ):
                selected.append(text)
        return selected
