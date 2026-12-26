"""``AgentToolkit`` — the shared stub LLMs and tools every action runner uses.

Part of the ``examples.llm_agent.agent_loop_v2`` example.
"""

from __future__ import annotations

from typing import ClassVar

from pirn_agents.tools.tool_factory import ToolFactory

from examples.llm_agent.agent_loop_v2.planner_stub_llm_provider import PlannerStubLLMProvider
from examples.llm_agent.agent_loop_v2.scripted_llm_provider import ScriptedLLMProvider
from examples.llm_agent.agent_loop_v2.stub_tool import StubTool


class AgentToolkit:
    """Holds the scripted LLM providers and the search / calculate / lookup tools."""

    _llm: ClassVar[ScriptedLLMProvider] = ScriptedLLMProvider(seed=42)
    _planner_llm: ClassVar[PlannerStubLLMProvider] = PlannerStubLLMProvider(seed=0)

    _search_tool: ClassVar[ToolFactory] = StubTool.bind(
        result_template="Search result for '{arg}': found 3 relevant documents "
        "covering historical context, current status, and future outlook.",
    ).named("search", description="Search for information on a topic.")
    _calculate_tool: ClassVar[ToolFactory] = StubTool.bind(
        result_template="calculate({arg}) = 6125.00"
    ).named("calculate", description="Evaluate a mathematical expression.")
    _lookup_tool: ClassVar[ToolFactory] = StubTool.bind(
        result_template="lookup('{arg}'): policy states standard 30-day processing "
        "window; exceptions require manager approval.",
    ).named("lookup", description="Look up a fact in the knowledge base.")

    @classmethod
    def llm(cls) -> ScriptedLLMProvider:
        return cls._llm

    @classmethod
    def planner_llm(cls) -> PlannerStubLLMProvider:
        return cls._planner_llm

    @classmethod
    def all_tools(cls) -> tuple[ToolFactory, ...]:
        return (cls._search_tool, cls._calculate_tool, cls._lookup_tool)
