"""``FakeBackends`` — deterministic stand-ins for tools, MCP services and subagents.

Part of the ``examples.llm_agent.agent_loop`` example.
"""

from __future__ import annotations

import hashlib
import random

from examples.llm_agent.agent_loop.session_context import SessionContext


class FakeBackends:
    """Simulated back-ends; each takes a seeded RNG so results are reproducible."""

    @staticmethod
    def rng(ctx: SessionContext, extra: str = "") -> random.Random:
        """Deterministic RNG seeded from current message + run_seed + iteration."""
        key = f"{ctx.current_message}|{ctx.run_seed}|{ctx.iteration}|{extra}"
        seed = int(hashlib.md5(key.encode()).hexdigest(), 16) % (2**32)
        return random.Random(seed)

    @staticmethod
    def tool(name: str, args: dict, rng: random.Random) -> str:
        if name == "get_weather":
            loc = args.get("location", "unknown")
            temp = rng.randint(8, 28)
            cond = rng.choice(["Clear", "Overcast", "Light rain", "Sunny", "Windy"])
            return f"{loc}: {cond}, {temp}°C"
        if name == "calculate":
            expr = args.get("expression", "0")
            try:
                return f"{expr} = {eval(expr, {'__builtins__': {}})}"
            except Exception:
                return f"could not evaluate: {expr}"
        if name == "read_file":
            n = rng.randint(1, 9)
            return f"[contents of {args.get('path', '?')}]: lorem ipsum policy text paragraph {n}"
        return f"[tool:{name}] ok"

    @staticmethod
    def mcp(name: str, args: dict, rng: random.Random) -> str:
        if name == "web_search":
            q = args.get("query", "")
            snippets = [
                f"Recent study on '{q}' shows promising results in Q{rng.randint(1, 4)} 2025.",
                f"Experts disagree on {q}; {rng.randint(2, 8)} competing frameworks proposed.",
                f"'{q}' trend up {rng.randint(10, 80)}% year-over-year according to new data.",
            ]
            return rng.choice(snippets)
        if name == "kb_search":
            topics = {
                "refund": "Refunds issued within 30 days. Digital goods non-refundable post-download.",
                "cancellation": "Cancel anytime; access continues to end of billing period.",
                "pricing": "Basic $9/mo · Pro $29/mo · Enterprise $99/mo.",
            }
            q = args.get("query", "").lower()
            for k, v in topics.items():
                if k in q:
                    return v
            return "No matching article found."
        if name == "fetch_url":
            words = rng.randint(200, 800)
            return f"[page content from {args.get('url', '?')}]: retrieved {words} words"
        return f"[mcp:{name}] ok"

    @staticmethod
    def subagent(name: str, args: dict, context: str, rng: random.Random) -> str:
        if name == "summarise":
            words = rng.randint(40, 120)
            pts = rng.randint(2, 5)
            return f"Summary ({words} words): {context[:80]}… Key points: {pts} identified."
        if name == "draft_email":
            tone = rng.choice(["professional", "empathetic", "concise"])
            return f"[{tone} email draft] Dear customer, regarding your request: {context[:60]}…"
        if name == "analyse":
            n = rng.randint(2, 6)
            return f"Analysis complete. {n} factors identified from: {context[:60]}…"
        return f"[subagent:{name}] processed: {context[:50]}"
