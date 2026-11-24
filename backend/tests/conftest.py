from __future__ import annotations

import asyncio
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

import pytest

from aistack.config import BootConfig
from aistack.core import DEFAULT_TENANT, Stack
from aistack.llm import Delta, ToolCall


class FakeLLM:
    """Scripted model. Responses are queued per agent name (taken from the system prompt).
    Each response is a string (final answer) or a list of (tool_name, args) tool calls."""

    def __init__(self) -> None:
        self.queues: dict[str, list[Any]] = defaultdict(list)
        self.calls: list[tuple[str, list[dict]]] = []
        self.n = 0

    def script(self, agent: str, *responses: Any) -> None:
        self.queues[agent].extend(responses)

    async def stream(self, settings, ref, messages, tools=None, temperature=0.3, max_tokens=None, on_usage=None):
        system = messages[0]["content"] if messages and messages[0]["role"] == "system" else ""
        m = re.match(r"You are (\w+)", system)
        agent = m.group(1) if m else "?"
        self.calls.append((agent, messages))
        q = self.queues.get(agent)
        resp = q.pop(0) if q else "done"
        await asyncio.sleep(0)
        if on_usage:
            await on_usage("fake", "fake-model", 10, 5)
        if isinstance(resp, str):
            yield Delta(text=resp)
            yield Delta(usage=(10, 5), finish="stop")
        else:
            calls = []
            for name, args in resp:
                self.n += 1
                calls.append(ToolCall(id=f"c{self.n}", name=name, arguments=json.dumps(args)))
            yield Delta(tool_calls=calls, usage=(10, 5), finish="tool_calls")

    async def complete(self, settings, ref, messages, tools=None, temperature=0.2, max_tokens=None, on_usage=None):
        from aistack.llm import Completion
        text = []
        async for d in self.stream(settings, ref, messages, tools, temperature, max_tokens, on_usage):
            text.append(d.text)
        return Completion("".join(text), "", [], (10, 5))

    async def embed(self, settings, texts):
        raise RuntimeError("no embeddings in tests")

    async def list_models(self, settings, refresh=False):
        return {"fake": {"ok": True, "models": ["fake-model"]}}

    async def close(self):
        pass

    @property
    def client(self):
        import httpx
        return httpx.AsyncClient()


@pytest.fixture
def boot(tmp_path: Path, monkeypatch) -> BootConfig:
    monkeypatch.setenv("AISTACK_DEFAULT_PROJECT", str(tmp_path / "proj"))
    return BootConfig(home=tmp_path / "home", database_url=f"sqlite+aiosqlite:///{tmp_path / 'test.db'}", daemon=False)


@pytest.fixture
async def stack(boot: BootConfig):
    boot.home.mkdir(parents=True, exist_ok=True)
    s = Stack(boot)
    s.llm = FakeLLM()  # type: ignore[assignment]
    await s.start()
    await s.patch_settings(DEFAULT_TENANT, {"sandbox": {"mode": "none"}, "orchestrator": {"idea_interval_hours": 0}})
    yield s
    await s.stop()


@pytest.fixture
async def project(stack: Stack):
    from aistack.models import Project
    return (await stack.db.list(DEFAULT_TENANT, "project", Project))[0]
