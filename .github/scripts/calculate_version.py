#!/usr/bin/env python3
"""
Derived version calculator for pirn — trunk-based development.

Version schema: MAJOR.MINOR.PATCH[.devRUN]

  MAJOR  — hardcoded in CI env (bump for breaking changes)
  MINOR  — latest MINOR on PyPI for that MAJOR + 1
  PATCH  — PR number (or 0 for main: push builds and dispatched releases)
  .devRUN — GitHub run number, appended only for TestPyPI preview builds

Where each event goes (PIR-877):

  pull_request to main          → TestPyPI dry-run (then verified from the index)
  push to main                  → build only; nothing is uploaded
  workflow_dispatch on main     → PyPI release (still gated by the `pypi` Environment)
  anything else                 → build only, with a .dev timestamp version

PyPI is queried at build time. If the package has never been published (PyPI
answers 404), MINOR starts at 0. If PyPI cannot answer after retries, a release
fails rather than guess; other events build with MINOR 0 and upload nothing to PyPI.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime

PACKAGE_NAME = os.environ.get("PACKAGE_NAME", "pirn").strip()
MAJOR_VERSION = int(os.environ.get("MAJOR_VERSION", "0").strip() or "0")
GITHUB_REF = os.environ.get("GITHUB_REF", "").strip()
GITHUB_SHA = os.environ.get("GITHUB_SHA", "").strip()
GITHUB_RUN_NUMBER = os.environ.get("GITHUB_RUN_NUMBER", "").strip()
GITHUB_EVENT_NAME = os.environ.get("GITHUB_EVENT_NAME", "push").strip()
GITHUB_BASE_REF = os.environ.get("GITHUB_BASE_REF", "").strip()
GITHUB_EVENT_ACTION = os.environ.get("GITHUB_EVENT_ACTION", "").strip()

# Seconds to wait before each retry of the PyPI query: four attempts over ~17s
# ride out a blip, and a real outage still fails the run inside a minute.
PYPI_RETRY_DELAYS = (2, 5, 10)


class PypiUnavailableError(Exception):
    """PyPI could not say which version is latest, so the next one is unknown."""


def get_pypi_version(package: str) -> tuple[int, int] | None:
    """Return (major, minor) of the latest published release.

    Returns None only when PyPI answers 404: the project does not exist yet, so
    this is its first release and MINOR starts at 0. Any other failure — a
    timeout, a 5xx, a network error, a response without a parseable version —
    is retried, then raised as PypiUnavailableError. It used to return None as
    well, which numbered a release 0.0.0 (PIR-877): an irreversible upload of a
    version that sorts below every real one.
    """
    url = f"https://pypi.org/pypi/{package}/json"
    failure: Exception | None = None
    for attempt, delay in enumerate((*PYPI_RETRY_DELAYS, None), start=1):
        print(f"Querying PyPI (attempt {attempt}): {url}")
        try:
            with urllib.request.urlopen(url, timeout=10) as resp:
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                print(f"{package} is not on PyPI (404) — first release, MINOR starts at 0")
                return None
            failure = exc
        except (OSError, ValueError) as exc:  # URLError and timeouts are OSErrors
            failure = exc
        else:
            version = str(data.get("info", {}).get("version", ""))
            m = re.match(r"^(\d+)\.(\d+)", version)
            if not m:
                raise PypiUnavailableError(
                    f"PyPI returned no parseable version for {package}: {version!r}"
                )
            return int(m.group(1)), int(m.group(2))
        if delay is None:
            break
        print(f"PyPI query failed ({failure}); retrying in {delay}s", file=sys.stderr)
        time.sleep(delay)
    raise PypiUnavailableError(
        f"PyPI did not report the latest {package} version after {attempt} attempts: {failure}"
    )


def extract_pr_number(ref: str) -> str | None:
    m = re.search(r"refs/pull/(\d+)/", ref)
    return m.group(1) if m else None


def calculate_version() -> tuple[str, bool, bool]:
    """Return (version, should_publish_testpypi, should_publish_pypi)."""
    is_pr = GITHUB_EVENT_NAME == "pull_request"
    is_pr_to_main = GITHUB_BASE_REF in ("main", "refs/heads/main")
    is_main_push = GITHUB_EVENT_NAME == "push" and GITHUB_REF == "refs/heads/main"
    # A PyPI release is an explicit act: someone runs the workflow from main
    # (PIR-877). Every push to main used to request a release instead, so each one
    # parked seven `pypi` deployments on an approval nobody gave, and the run ended
    # cancelled — 271 of 275 completed push runs, so no push reported whether main
    # still builds. A push now builds the same release-shaped version and stops.
    #
    # A dispatch rather than a tag: releases have never been tagged (the repo has
    # no release tags), the version is derived from PyPI history rather than from
    # a tag, and the `pypi` Environment only deploys from protected branches.
    is_main_release = GITHUB_EVENT_NAME == "workflow_dispatch" and GITHUB_REF == "refs/heads/main"

    pr_number = extract_pr_number(GITHUB_REF) if is_pr else None

    should_publish_testpypi = is_pr and is_pr_to_main and GITHUB_EVENT_ACTION != "closed"
    # Only the dispatch. A merged-PR (`closed`) path used to publish too; the
    # workflow never subscribes to `closed`, so it was dead, but it would have come
    # back to life — as a second, implicit release trigger — the day someone did.
    should_publish_pypi = is_main_release

    try:
        pypi = get_pypi_version(PACKAGE_NAME)
    except PypiUnavailableError as exc:
        if should_publish_pypi:
            # A release must know what it follows; guessing uploads 0.0.0.
            raise PypiUnavailableError(f"refusing to release: {exc}") from exc
        # Nothing reaches PyPI from this run, so a provisional MINOR only names
        # build artifacts (and TestPyPI dev builds), as it always has.
        print(f"::warning::{exc} — not a release, so building with MINOR=0", file=sys.stderr)
        pypi = None
    if pypi is None:
        new_minor = 0
    else:
        pypi_major, pypi_minor = pypi
        new_minor = (pypi_minor + 1) if pypi_major == MAJOR_VERSION else 1

    if is_main_push or is_main_release:
        version = f"{MAJOR_VERSION}.{new_minor}.0"
    elif is_pr and pr_number:
        version = f"{MAJOR_VERSION}.{new_minor}.{pr_number}"
        if should_publish_testpypi and GITHUB_RUN_NUMBER:
            version = f"{version}.dev{GITHUB_RUN_NUMBER}"
    else:
        # Feature branch push — dev version with timestamp
        stamp = datetime.now().strftime("%H%M%S")
        version = f"{MAJOR_VERSION}.{new_minor}.0.dev{stamp}"

    print(
        f"GITHUB_REF={GITHUB_REF!r} EVENT={GITHUB_EVENT_NAME!r} "
        f"ACTION={GITHUB_EVENT_ACTION!r} BASE={GITHUB_BASE_REF!r}"
    )
    print(f"is_pr={is_pr} pr_to_main={is_pr_to_main} pr_number={pr_number}")
    print(f"testpypi={should_publish_testpypi} pypi={should_publish_pypi}")
    print(f"Version: {version}")

    return version, should_publish_testpypi, should_publish_pypi


def main():
    try:
        version, testpypi, pypi = calculate_version()
    except PypiUnavailableError as exc:
        print(f"::error::{exc}", file=sys.stderr)
        sys.exit(1)

    gh_output = os.environ.get("GITHUB_OUTPUT")
    if gh_output:
        with open(gh_output, "a") as f:
            f.write(f"version={version}\n")
            f.write(f"should_publish_testpypi={str(testpypi).lower()}\n")
            f.write(f"should_publish_pypi={str(pypi).lower()}\n")

    return version


if __name__ == "__main__":
    main()
