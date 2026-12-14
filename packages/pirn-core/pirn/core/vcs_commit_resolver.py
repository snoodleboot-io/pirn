from __future__ import annotations

import asyncio
import logging
import os
import subprocess
import threading
from typing import ClassVar


class VcsCommitResolver:
    """Finds the calling project's git commit for ``RunResult.runtime_info``.

    The commit is read with ``git rev-parse --short HEAD`` in the process's
    working directory.  That is a subprocess, so it never runs on the event
    loop: ``resolve`` answers from a cache when it can and otherwise runs git
    on a worker thread.  The answer is cached for the life of the process, per
    working directory, so a process pays for git once rather than on every
    run -- a nested run, a loop iteration and a trigger's next fire all
    reuse it.  The code a process runs is the code it imported, so the commit
    seen at its first run is the one that describes every later run too.

    A failure is cached like a success: ``vcs_commit`` is then ``""``.  When
    git exits non-zero (not a repository, no commits) that is silent; when
    running git raises (not installed, timed out) a warning with the traceback
    is logged, once, when the failure happens.
    """

    _logger: ClassVar[logging.Logger] = logging.getLogger(__name__)
    # Working directory -> resolved short SHA, or "" when it could not be read.
    _resolved: ClassVar[dict[str, str]] = {}
    # Serialises first resolutions, so concurrent runs start git once per
    # directory however many threads and loops ask at the same moment.
    _lock: ClassVar[threading.Lock] = threading.Lock()
    # Seconds git may take before the commit is given up as unknown.
    _timeout_seconds: ClassVar[float] = 2.0

    @classmethod
    async def resolve(cls) -> str:
        """Return the short HEAD SHA of the working directory's repository.

        Never blocks the event loop: a cached answer is returned at once, and
        a first resolution runs git on a worker thread.

        Returns:
            The short SHA, or ``""`` when it cannot be determined.
        """
        try:
            cwd = os.getcwd()
        except OSError:
            # The working directory was removed; git could not run there either.
            return ""
        cached = cls._resolved.get(cwd)
        if cached is not None:
            return cached
        return await asyncio.to_thread(cls._resolve_once, cwd)

    @classmethod
    def _resolve_once(cls, cwd: str) -> str:
        with cls._lock:
            cached = cls._resolved.get(cwd)
            if cached is None:
                cached = cls._read_head(cwd)
                cls._resolved[cwd] = cached
            return cached

    @classmethod
    def _read_head(cls, cwd: str) -> str:
        try:
            result = subprocess.run(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=cwd,
                capture_output=True,
                text=True,
                timeout=cls._timeout_seconds,
            )
        except Exception:
            cls._logger.warning(
                "VcsCommitResolver: resolving the VCS commit via `git rev-parse` raised; "
                "runtime_info.vcs_commit will be empty",
                exc_info=True,
            )
            return ""
        return result.stdout.strip() if result.returncode == 0 else ""
