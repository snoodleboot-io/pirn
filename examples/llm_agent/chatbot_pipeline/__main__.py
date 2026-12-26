"""Entry point: ``python -m examples.llm_agent.chatbot_pipeline``."""

import asyncio

from examples.llm_agent.chatbot_pipeline.chatbot_pipeline_example import ChatbotPipelineExample

if __name__ == "__main__":
    asyncio.run(ChatbotPipelineExample.main())
