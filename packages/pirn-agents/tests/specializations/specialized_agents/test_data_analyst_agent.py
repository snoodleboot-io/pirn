"""Tests for :class:`DataAnalystAgent`."""

from __future__ import annotations

import unittest

from pirn.core.err import Err
from pirn.core.knot_config import KnotConfig
from pirn.core.run_request import RunRequest
from pirn.tapestry import Tapestry

from pirn_agents.specializations.specialized_agents.data_analyst_agent import (
    DataAnalystAgent,
)
from pirn_agents.types.messaging.agent_response import AgentResponse
from tests.specializations.conftest import (
    StubDatabaseConnectionPool,
    StubLLMProvider,
)


class TestDataAnalystAgentProcess(unittest.IsolatedAsyncioTestCase):
    async def test_rejects_non_pool(self) -> None:
        llm = StubLLMProvider(["SELECT 1", "Looks fine."])
        pool = StubDatabaseConnectionPool()
        agent = DataAnalystAgent(
            question="how many users?",
            llm=llm,
            pool=pool,
            _config=KnotConfig(id="analyst"),
        )
        result = await agent({"question": "how many users?", "llm": llm, "pool": "not-a-pool"})
        assert isinstance(result, Err)
        assert result.record.exc_type == "ValidationError"

    async def test_rejects_non_string_schema(self) -> None:
        llm = StubLLMProvider(["SELECT 1", "ok"])
        pool = StubDatabaseConnectionPool()
        agent = DataAnalystAgent(
            question="?",
            llm=llm,
            pool=pool,
            _config=KnotConfig(id="analyst"),
        )
        with self.assertRaisesRegex(TypeError, "schema_description"):
            await agent.process(question="?", llm=llm, pool=pool, schema_description=123)  # pyright: ignore[reportArgumentType]  # int instead of string description: exercises the type check


class TestDataAnalystAgentHappyPath(unittest.IsolatedAsyncioTestCase):
    async def test_runs_sql_then_writes_analysis(self) -> None:
        llm = StubLLMProvider(
            [
                "SELECT count(*) FROM users",
                "There are 7 users; growth is steady.",
            ]
        )
        pool = StubDatabaseConnectionPool(rows=[(7,)])
        with Tapestry() as t:
            DataAnalystAgent(
                question="how many users do we have?",
                llm=llm,
                pool=pool,
                schema_description="users(id, name)",
                _config=KnotConfig(id="analyst"),
            )
        result = await t.run(RunRequest())
        assert result.succeeded
        response = result.outputs["analyst"]
        assert isinstance(response, AgentResponse)
        assert "SQL:" in response.data
        assert "Analysis:" in response.data
        assert "7 users" in response.data
        assert pool.queries == ["SELECT count(*) FROM users"]
