"""Two-interpreter record/replay of tool calls (PIR-840).

A run is recorded in one Python process and replayed in a **different** one, with
different ``PYTHONHASHSEED`` values, over a ``SQLiteHistory`` and a
``LocalDiskDataStore`` on disk. This is the case an identity-keyed capability can
never satisfy: an in-process test cannot tell a content hash from a per-instance
identity token, because both are stable inside one interpreter.

The work runs in :mod:`_cross_process_replay_worker`; every scenario is recorded in
one subprocess and replayed in a second, and each test method asserts on one
scenario's outcome. Real tool executions are appended to a log file, so "served
from the recording" is observed across the process boundary rather than inferred.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from typing import Any, ClassVar

import pytest

REFUSED = {"outcome": "REFUSED", "error": "ReplayMismatchError"}


@pytest.mark.timeout(120)
class TestCrossProcessToolReplay(unittest.TestCase):
    """Record in one interpreter, replay in another, per scenario."""

    scenarios: ClassVar[tuple[str, ...]] = (
        "literal_call",
        "upstream_call",
        "toolset",
        "read_file_same_root",
        "read_file_root_swap",
        "toolset_root_swap",
        "stateful_tool",
        "wrapped_closure",
        "default_argument",
        "subclass_input",
        "factory_class",
    )
    #: Replayed from a copy of the worker at another path: a different script.
    other_script_scenarios: ClassVar[tuple[str, ...]] = ("main_script",)
    recorded: ClassVar[dict[str, Any]]
    replayed: ClassVar[dict[str, Any]]
    invocations_after_record: ClassVar[Counter[str]]
    invocations_after_replay: ClassVar[Counter[str]]
    _tmp: ClassVar[tempfile.TemporaryDirectory[str]]

    @classmethod
    def setUpClass(cls) -> None:
        cls._tmp = tempfile.TemporaryDirectory()
        workdir = Path(cls._tmp.name)
        worker = Path(__file__).with_name("_cross_process_replay_worker.py")
        other_script = workdir / "other_script" / "search_script.py"
        other_script.parent.mkdir()
        other_script.write_text(worker.read_text())
        cls.recorded = cls._run_worker(
            worker,
            "record",
            workdir,
            (*cls.scenarios, *cls.other_script_scenarios),
            hash_seed="11",
            tenant="prod",
        )
        cls.invocations_after_record = cls._invocations(workdir)
        cls.replayed = {
            **cls._run_worker(
                worker, "replay", workdir, cls.scenarios, hash_seed="22", tenant="test"
            ),
            **cls._run_worker(
                other_script,
                "replay",
                workdir,
                cls.other_script_scenarios,
                hash_seed="33",
                tenant="prod",
            ),
        }
        cls.invocations_after_replay = cls._invocations(workdir)

    @classmethod
    def tearDownClass(cls) -> None:
        cls._tmp.cleanup()

    @classmethod
    def _run_worker(
        cls,
        worker: Path,
        mode: str,
        workdir: Path,
        scenarios: tuple[str, ...],
        *,
        hash_seed: str,
        tenant: str,
    ) -> dict[str, Any]:
        """Run ``worker`` in a fresh interpreter and return its JSON summary."""
        package_root = Path(__file__).resolve().parents[2]
        inherited = os.environ.get("PYTHONPATH")
        env = {
            **os.environ,
            "PYTHONHASHSEED": hash_seed,
            "PIRN_ALLOW_UNSIGNED": "1",
            "PIRN_REPLAY_WORKDIR": str(workdir),
            "PIRN_REPLAY_TENANT": tenant,
            "PYTHONPATH": os.pathsep.join([str(package_root), *([inherited] if inherited else [])]),
        }
        completed = subprocess.run(
            [sys.executable, str(worker), mode, str(workdir), *scenarios],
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
    def _invocations(workdir: Path) -> Counter[str]:
        """Count real tool executions logged by either process."""
        log = workdir / "invocations.log"
        return Counter(log.read_text().split()) if log.exists() else Counter()

    def test_the_two_interpreters_really_executed_each_tool_once_while_recording(self) -> None:
        """Guards the other assertions: the counts they compare against are real."""
        assert all(entry["outcome"] == "RECORDED" for entry in self.recorded.values())
        assert self.invocations_after_record == Counter(
            {"add": 3, "tenant_add": 1, "lookup": 1, "tenant_default": 1, "search": 1}
        )

    def test_no_tool_is_invoked_again_during_replay(self) -> None:
        assert self.invocations_after_replay == self.invocations_after_record

    def test_a_decorated_tool_with_a_literal_call_is_served_from_the_recording(self) -> None:
        replay = self.replayed["literal_call"]

        assert replay["outcome"] == "SERVED"
        assert replay["output"] == self.recorded["literal_call"]["output"]
        assert replay["output"]["result"] == 3

    def test_a_decorated_tool_with_an_upstream_call_is_served_from_the_recording(self) -> None:
        replay = self.replayed["upstream_call"]

        assert replay["outcome"] == "SERVED"
        assert replay["output"] == self.recorded["upstream_call"]["output"]

    def test_a_knot_holding_a_toolset_is_served_from_the_recording(self) -> None:
        replay = self.replayed["toolset"]

        assert replay["outcome"] == "SERVED"
        assert replay["output"] == self.recorded["toolset"]["output"] == 3

    def test_a_file_tool_bound_to_the_same_root_is_served_from_the_recording(self) -> None:
        replay = self.replayed["read_file_same_root"]

        assert replay["outcome"] == "SERVED"
        assert replay["output"] == self.recorded["read_file_same_root"]["output"]

    def test_a_file_tool_bound_to_a_different_root_refuses_instead_of_serving(self) -> None:
        assert self.replayed["read_file_root_swap"] == REFUSED

    def test_a_toolset_whose_tool_is_bound_to_a_different_root_refuses(self) -> None:
        """Regression for the measured false match: a toolset hashed by tool names only."""
        assert self.replayed["toolset_root_swap"] == REFUSED

    def test_a_stateful_tool_without_a_canonical_state_stays_identity_keyed(self) -> None:
        assert self.replayed["stateful_tool"] == REFUSED

    def test_a_wraps_decorator_closing_over_config_refuses(self) -> None:
        """Review of #310: ``@tool @scoped(tenant)`` copied the qualname and hid the tenant."""
        assert self.replayed["wrapped_closure"] == REFUSED

    def test_a_default_argument_read_at_import_refuses(self) -> None:
        """A default is behaviour the schema does not carry, so it must be in the identity."""
        assert self.replayed["default_argument"] == REFUSED

    def test_a_subclass_with_an_input_its_base_lacks_refuses_when_that_input_differs(
        self,
    ) -> None:
        """Review of #310 (inherited opt-in), restated: the extra input is bound, so hashed."""
        assert self.replayed["subclass_input"] == REFUSED

    def test_classes_built_by_a_factory_refuse(self) -> None:
        """Review of #310: ``make_scaled(10)`` was served as ``make_scaled(1000)``."""
        assert self.replayed["factory_class"] == REFUSED

    def test_a_same_named_tool_in_a_different_script_refuses(self) -> None:
        """Review of #310: two ``__main__`` scripts defining ``search`` collided."""
        assert self.replayed["main_script"] == REFUSED
