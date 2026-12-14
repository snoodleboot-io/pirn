"""Two-interpreter record/replay of a knot holding a declared connector (PIR-851).

An undeclared connector hashes by its per-instance token, which no other process
can reproduce, so replay elsewhere refuses. A connector the operator declared
(``declare_identity("prod-db@v3")``) hashes by its class and that string, so a
second interpreter declaring the same identity is served the recording, and one
declaring another identity refuses. The credential differs between the two
processes on purpose: a secret is never identity.

The work runs in :mod:`_declared_resource_replay_worker`, recorded in one fresh
interpreter and replayed in a second with a different ``PYTHONHASHSEED``.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any, ClassVar

import pytest

SCENARIOS = ("declared", "redeclared", "undeclared")
REFUSED = {"outcome": "REFUSED", "error": "ReplayMismatchError"}


@pytest.mark.timeout(120)
class TestCrossProcessDeclaredResourceReplay(unittest.TestCase):
    recorded: ClassVar[dict[str, Any]]
    replayed: ClassVar[dict[str, Any]]
    invocations_after_record: ClassVar[int]
    invocations_after_replay: ClassVar[int]
    _tmp: ClassVar[tempfile.TemporaryDirectory[str]]

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        workdir = Path(cls._tmp.name)
        cls.recorded = cls._run_worker("record", workdir, hash_seed="11")
        cls.invocations_after_record = cls._invocations(workdir)
        cls.replayed = cls._run_worker("replay", workdir, hash_seed="22")
        cls.invocations_after_replay = cls._invocations(workdir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @staticmethod
    def _run_worker(mode: str, workdir: Path, *, hash_seed: str) -> dict[str, Any]:
        """Run the worker in a fresh interpreter and return its JSON summary."""
        worker = Path(__file__).with_name("_declared_resource_replay_worker.py")
        env = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("COV_CORE_", "COVERAGE_"))
        }
        env.update(
            {
                "PYTHONHASHSEED": hash_seed,
                "PIRN_ALLOW_UNSIGNED": "1",
                "PIRN_REPLAY_WORKDIR": str(workdir),
                "PYTHONPATH": os.pathsep.join(entry for entry in sys.path if entry),
            }
        )
        completed = subprocess.run(
            [sys.executable, str(worker), mode, str(workdir), *SCENARIOS],
            capture_output=True,
            text=True,
            env=env,
            timeout=110,
            check=False,
        )
        assert completed.returncode == 0, (
            f"{mode} worker failed ({completed.returncode}):\n{completed.stderr}"
        )
        return json.loads(completed.stdout.strip().splitlines()[-1])

    @staticmethod
    def _invocations(workdir: Path) -> int:
        log = workdir / "invocations.log"
        return len(log.read_text().split()) if log.exists() else 0

    def test_every_scenario_really_ran_while_recording(self) -> None:
        assert all(entry["outcome"] == "RECORDED" for entry in self.recorded.values())
        assert self.invocations_after_record == len(SCENARIOS)

    def test_the_same_declared_identity_is_served_in_another_interpreter(self) -> None:
        replay = self.replayed["declared"]

        assert replay == {"outcome": "SERVED", "output": "warehouse:42"}

    def test_a_different_declared_identity_refuses(self) -> None:
        assert self.replayed["redeclared"] == REFUSED

    def test_an_undeclared_connector_refuses_in_another_interpreter(self) -> None:
        assert self.replayed["undeclared"] == REFUSED

    def test_nothing_ran_again_during_replay(self) -> None:
        assert self.invocations_after_replay == self.invocations_after_record
