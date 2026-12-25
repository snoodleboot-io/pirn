"""Two-interpreter record/replay of resource-backed tool calls (PIR-851).

A tool bound to a live resource can only replay in another process if the
resource's identity is declared: every resource is rebuilt in each interpreter, so
its per-instance token never repeats. This runs each scenario in
:mod:`_declared_identity_replay_worker`, recorded in one fresh interpreter and
replayed in a second with a different ``PYTHONHASHSEED``, over a ``SQLiteHistory``
and a ``LocalDiskDataStore`` on disk, and checks for SQL, retriever, RAG, MCP,
``AgentTool``, web search and sandbox tools:

* the same declared identity is served from the recording, and the resource is
  not touched again (the invocation log is shared across the processes);
* a different declared identity refuses;
* an undeclared resource refuses, as before PIR-851.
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

#: Each tool family, and what one recorded call really executes.
FAMILIES: dict[str, Counter[str]] = {
    "sql": Counter({"sql_query": 1}),
    "retriever": Counter({"store_search": 1}),
    "rag": Counter({"store_search": 1, "llm_chat": 1}),
    "mcp": Counter({"mcp_call": 1}),
    "agent": Counter({"llm_chat": 1}),
    "search": Counter({"web_search": 1}),
    "sandbox": Counter({"sandbox_run": 1}),
}
#: The families every outcome is checked for; the rest are served-only.
FULL_MATRIX = ("sql", "retriever", "mcp", "agent")


@pytest.mark.timeout(120)
class TestCrossProcessDeclaredIdentityReplay(unittest.TestCase):
    """Record in one interpreter, replay in another, per scenario."""

    scenarios: ClassVar[tuple[str, ...]] = (
        *(f"{family}_declared" for family in FAMILIES),
        *(f"{family}_redeclared" for family in FULL_MATRIX),
        *(f"{family}_undeclared" for family in (*FULL_MATRIX, "rag")),
    )
    recorded: ClassVar[dict[str, Any]]
    replayed: ClassVar[dict[str, Any]]
    invocations_after_record: ClassVar[Counter[str]]
    invocations_after_replay: ClassVar[Counter[str]]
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

    @classmethod
    def _run_worker(cls, mode: str, workdir: Path, *, hash_seed: str) -> dict[str, Any]:
        """Run the worker in a fresh interpreter and return its JSON summary."""
        worker = Path(__file__).with_name("_declared_identity_replay_worker.py")
        package_root = Path(__file__).resolve().parents[2]
        inherited = os.environ.get("PYTHONPATH")
        env = {
            **os.environ,
            "PYTHONHASHSEED": hash_seed,
            "PIRN_ALLOW_UNSIGNED": "1",
            "PIRN_REPLAY_WORKDIR": str(workdir),
            "PYTHONPATH": os.pathsep.join([str(package_root), *([inherited] if inherited else [])]),
        }
        completed = subprocess.run(
            [sys.executable, str(worker), mode, str(workdir), *cls.scenarios],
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
        """Count real resource executions logged by either process."""
        log = workdir / "invocations.log"
        return Counter(log.read_text().split()) if log.exists() else Counter()

    def test_every_scenario_ran_its_resources_while_recording(self) -> None:
        """Guards the other assertions: the counts they compare against are real."""
        expected: Counter[str] = Counter()
        for scenario in self.scenarios:
            expected.update(FAMILIES[scenario.split("_", 1)[0]])

        assert all(entry["outcome"] == "RECORDED" for entry in self.recorded.values())
        assert all(entry["output"]["status"] == "ok" for entry in self.recorded.values())
        assert self.invocations_after_record == expected

    def test_no_resource_is_touched_again_during_replay(self) -> None:
        assert self.invocations_after_replay == self.invocations_after_record

    def test_each_tool_on_resources_declaring_the_same_identity_is_served(self) -> None:
        for family in FAMILIES:
            scenario = f"{family}_declared"
            with self.subTest(scenario=scenario):
                replay = self.replayed[scenario]

                assert replay["outcome"] == "SERVED", replay
                assert replay["output"] == self.recorded[scenario]["output"]

    def test_each_tool_on_a_resource_declaring_another_identity_refuses(self) -> None:
        for family in FULL_MATRIX:
            with self.subTest(family=family):
                assert self.replayed[f"{family}_redeclared"] == REFUSED

    def test_each_tool_on_an_undeclared_resource_refuses(self) -> None:
        for family in (*FULL_MATRIX, "rag"):
            with self.subTest(family=family):
                assert self.replayed[f"{family}_undeclared"] == REFUSED

    def test_the_served_values_are_the_tools_real_outputs(self) -> None:
        """The recording holds what the resource returned, not an empty shell."""
        sql = self.replayed["sql_declared"]["output"]["result"]
        rag = self.replayed["rag_declared"]["output"]["result"]
        mcp = self.replayed["mcp_declared"]["output"]["result"]
        agent = self.replayed["agent_declared"]["output"]["result"]

        assert sql["rows"] == [["a"], ["b"]]
        assert rag["answer"] == "the recorded answer"
        assert mcp == "hello"
        assert agent == "agent:the recorded answer"
