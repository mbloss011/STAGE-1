"""Guard rails: sandbox refusal, token and time limits."""

import asyncio
from pathlib import Path

from stage1 import sandbox
from stage1.config import SandboxSettings, resolve_sandbox_mode
from stage1.core import DEFAULT_TENANT as T
from stage1.models import Task
from stage1.orchestrator import Orchestrator


async def test_unavailable_sandbox_refuses(monkeypatch, tmp_path: Path):
    monkeypatch.setattr("stage1.config.shutil.which", lambda _: None)
    assert resolve_sandbox_mode("auto") == "unavailable"
    code, out = await sandbox.run(SandboxSettings(mode="auto"), tmp_path, "echo hi")
    assert code == 126 and "No sandbox available" in out


async def test_explicit_none_runs(tmp_path: Path):
    code, out = await sandbox.run(SandboxSettings(mode="none"), tmp_path, "echo hi")
    assert code == 0 and "hi" in out


async def _guarded(stack, project, t, orch):
    agent = await orch._pick_executor(T, t)
    orch.running[t.id] = (T, asyncio.create_task(orch._guard(T, t.id, agent, project)))
    await orch.running[t.id][1]
    return await stack.db.get(T, "task", t.id, Task)


async def test_task_token_limit_blocks_task(stack, project):
    orch = stack.orchestrator = Orchestrator(stack)
    await stack.patch_settings(T, {"limits": {"task_tokens": 20}})
    orch._limits_cache[T] = 20
    t = Task(project=project.id, title="big", verify="true")
    await stack.db.put(T, "task", t, project=project.id)
    t = await _guarded(stack, project, t, orch)
    assert t.status == "blocked" and "token limit" in t.question


async def test_task_time_limit_blocks_task(stack, project, monkeypatch):
    orch = stack.orchestrator = Orchestrator(stack)
    await stack.patch_settings(T, {"limits": {"task_minutes": 1}})

    async def slow(*a, **k):
        t = await stack.db.get(T, "task", a[1], Task)
        await orch._set(T, t, "active")
        await asyncio.sleep(5)

    monkeypatch.setattr(orch, "run_task", slow)
    real = asyncio.timeout
    monkeypatch.setattr("stage1.orchestrator.asyncio.timeout", lambda _s: real(0.05))
    t = Task(project=project.id, title="slow")
    await stack.db.put(T, "task", t, project=project.id)
    t = await _guarded(stack, project, t, orch)
    assert t.status == "blocked" and "time limit" in t.question


async def test_daily_token_limit_pauses_scheduling(stack, project):
    orch = stack.orchestrator = Orchestrator(stack)
    await stack.patch_settings(T, {"limits": {"daily_tokens": 100}})
    await stack.db.add_usage(T, project.id, "builder", "fake", "m", 90, 20)
    t = Task(project=project.id, title="later")
    await stack.db.put(T, "task", t, project=project.id)
    await orch.tick(T)
    assert not orch.running and orch.status(T)["budget_paused"]
