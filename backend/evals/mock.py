"""Offline stand-in for the model: the Builder writes the case's reference solution, everyone else agrees."""

from __future__ import annotations

import json
import re
from typing import Any

from stage1.llm import Completion, Delta, ToolCall

from .suite import Case


class MockLLM:
    def __init__(self, case: Case):
        self.case = case
        self.n = 0
        self.wrote: set[str] = set()

    async def stream(self, settings, ref, messages, tools=None, temperature=0.3, max_tokens=None, on_usage=None):
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        m = re.match(r"You are (\w+)", system)
        agent = m.group(1) if m else "?"
        last = messages[-1]
        usage = (100, 20)
        if on_usage:
            await on_usage("mock", "mock", *usage)
        if agent == "Builder" and last.get("role") != "tool":
            calls = []
            for path, content in self.case.solution.items():
                self.n += 1
                calls.append(ToolCall(id=f"m{self.n}", name="write_file", arguments=json.dumps({"path": path, "content": content})))
            yield Delta(tool_calls=calls, usage=usage, finish="tool_calls")
            return
        text: Any = '{"verdict": "pass", "feedback": ""}' if agent == "Reviewer" else "Done."
        yield Delta(text=text)
        yield Delta(usage=usage, finish="stop")

    async def complete(self, settings, ref, messages, tools=None, temperature=0.2, max_tokens=None, on_usage=None):
        text = []
        async for d in self.stream(settings, ref, messages, tools, temperature, max_tokens, on_usage):
            text.append(d.text)
        return Completion("".join(text), "", [], (100, 20))

    async def embed(self, settings, texts):
        raise RuntimeError("no embeddings offline")

    async def list_models(self, settings, refresh=False):
        return {"mock": {"ok": True, "models": ["mock"]}}

    async def close(self):
        pass

    @property
    def client(self):
        import httpx
        return httpx.AsyncClient()
