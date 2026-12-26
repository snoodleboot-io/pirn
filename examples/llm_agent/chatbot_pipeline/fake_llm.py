"""``FakeLlm`` — simulated LLM API call. Replace with real SDK calls.

Part of the ``examples.llm_agent.chatbot_pipeline`` example.
"""

import asyncio
import json


class FakeLlm:
    """Stand-in for an LLM client (anthropic, openai, etc.)."""

    @staticmethod
    async def call(system: str, user: str, max_tokens: int = 200) -> dict:
        """Simulates an LLM API call. Replace with real SDK calls."""
        await asyncio.sleep(0.03)  # simulate ~30ms API latency
        if "classify intent" in system.lower():
            return {"content": json.dumps({"label": "question", "confidence": 0.92})}
        if "extract entities" in system.lower():
            words = user.split()
            entities = [{"type": "TOPIC", "value": w} for w in words if len(w) > 5][:3]
            return {"content": json.dumps(entities)}
        if "retrieve" in system.lower():
            return {"content": "Our Pro plan includes unlimited API calls and priority support."}
        # generation
        return {
            "content": f"Based on the context: {user[:80]}... Here is a helpful response.",
            "model": "claude-sonnet-4-6",
            "usage": {"input_tokens": 150, "output_tokens": 80},
            "stop_reason": "end_turn",
        }
