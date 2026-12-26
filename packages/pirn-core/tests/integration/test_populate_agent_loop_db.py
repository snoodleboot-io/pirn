"""Populate examples/pirn.db with agent_loop session runs for the explorer."""

from __future__ import annotations

# cross-domain: skipped in per-package isolation, run by the unified suite (SCD-24)
import pytest as _pytest

_pytest.importorskip("pirn_agents")
pytestmark = _pytest.mark.cross_domain

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))

from examples.llm_agent.agent_loop.agent_loop_example import AgentLoopExample
from examples.llm_agent.agent_loop.session_context import SessionContext
from examples.llm_agent.agent_loop.session_finalizer import SessionFinalizer

from pirn.backends.sqlite.sqlite_history import SQLiteHistory

DB = Path(__file__).resolve().parents[4] / "examples" / "pirn.db"


@pytest.mark.parametrize("seed", [1, 2, 3])
async def test_run_session_to_db(seed: int) -> None:
    history = SQLiteHistory(path=str(DB))
    try:
        ctx = AgentLoopExample.make_session(run_seed=seed)
        t = AgentLoopExample.build_tapestry(initial_ctx=ctx, history=history)
        r = await t.run(extensible=True)
        assert r.succeeded, f"seed={seed}: {r.exceptions}"
        final: SessionContext = r.outputs[SessionFinalizer.node_id()]
        assert final.done
        assert len(final.responses) > 0
    finally:
        history.close()
