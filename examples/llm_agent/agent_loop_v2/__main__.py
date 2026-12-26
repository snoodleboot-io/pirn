"""Entry point: ``python -m examples.llm_agent.agent_loop_v2``."""

import asyncio

from examples.llm_agent.agent_loop_v2.agent_loop_v2_example import AgentLoopV2Example

if __name__ == "__main__":
    asyncio.run(AgentLoopV2Example.main())
