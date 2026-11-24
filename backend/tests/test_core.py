from __future__ import annotations

import asyncio
import io
import zipfile
from pathlib import Path

import pytest

from aistack.agent import AgentRun, to_llm
from aistack.core import DEFAULT_TENANT as T
from aistack.llm import ThinkSplitter, parse_json
from aistack.models import Goal, Session, Task
from aistack.orchestrator import Orchestrator
from aistack.skills import Skills
from aistack.tools import ToolCtx, allowed


# ───────────────────────────────────────────── units
def test_think_splitter_handles_split_tags():
    s = ThinkSplitter()
    out = [s.feed(c) for c in ["Hi <thi", "nk>secret", " plan</th", "ink> answer"]] + [s.flush()]
    assert "".join(t for t, _ in out) == "Hi  answer"
    assert "".join(r for _, r in out) == "secret plan"


def test_parse_json_variants():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_json('Sure! {"verdict": "pass"} hope that helps') == {"verdict": "pass"}
    assert parse_json("[1, 2]") == [1, 2]
    with pytest.raises(ValueError):
        parse_json("no json here")


def test_tool_patterns():
    assert allowed(["*"], "bash")
    assert not allowed(["*", "!bash"], "bash")
    assert allowed(["read_file", "mcp__*"], "mcp__gh__search")
    assert not allowed(["read_file"], "write_file")


def test_transcript_repair_answers_dangling_tool_calls():
    rows = [{"role": "user", "content": "hi"},
            {"role": "assistant", "content": "", "tool_calls": [{"id": "x", "name": "bash", "arguments": "{}"}]},
            {"role": "assistant", "content": "", "error": "boom"}]
    msgs = to_llm(rows)
    assert msgs[-1] == {"role": "tool", "tool_call_id": "x", "content": "ERROR: interrupted before completion"}


def test_skill_zip_rejects_traversal(tmp_path: Path):
    sk = Skills(tmp_path / "skills")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("good/SKILL.md", "---\nname: good\ndescription: d\n---\nbody")
        z.writestr("../evil.txt", "x")
    with pytest.raises(ValueError):
        sk.install_zip(buf.getvalue(), "global", None)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("pkg/good/SKILL.md", "---\nname: good\ndescription: does good\n---\nbody")
        z.writestr("pkg/good/scripts/run.py", "print(1)")
    assert sk.install_zip(buf.getvalue(), "global", None) == ["good"]
    assert sk.get("good", None).files() == ["scripts/run.py"]


# ───────────────────────────────────────────── agent loop
async def test_agent_uses_tools_and_persists_transcript(stack, project):
    stack.llm.script("Builder", [("write_file", {"path": "hello.txt", "content": "hi"})], "Wrote hello.txt.")
    s = Session(project=project.id, agent="builder")
    await stack.save_session(T, s)
    builder = await stack.agent(T, "builder")
    out = await AgentRun(stack, T, project, s, builder).run("make hello.txt")
    assert out == "Wrote hello.txt."
    assert (Path(project.path) / "hello.txt").read_text() == "hi"
    msgs = await stack.db.messages(T, s.id)
    assert [m["role"] for m in msgs] == ["user", "assistant", "tool", "assistant"]
    assert msgs[2]["content"].startswith("created hello.txt")


async def test_file_tools_are_confined(stack, project):
    s = Session(project=project.id)
    lead = await stack.agent(T, "lead")
    run = AgentRun(stack, T, project, s, lead)
    ctx = ToolCtx(stack, T, project, s, lead, run)
    with pytest.raises(PermissionError):
        ctx.path("../outside.txt")
    with pytest.raises(PermissionError):
        ctx.path("/etc/passwd")


async def test_parallel_delegation(stack, project):
    stack.llm.script("Lead", [("delegate", {"agent": "Researcher", "task": "look into A"}),
                              ("delegate", {"agent": "Builder", "task": "build B"})], "Both done.")
    stack.llm.script("Researcher", "A is fine.")
    stack.llm.script("Builder", "B built.")
    s = Session(project=project.id, agent="lead")
    await stack.save_session(T, s)
    out = await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run("do A and B")
    assert out == "Both done."
    tool_rows = [m for m in await stack.db.messages(T, s.id) if m["role"] == "tool"]
    assert any("A is fine." in m["content"] for m in tool_rows)
    assert any("B built." in m["content"] for m in tool_rows)
    subs = [x for x in await stack.db.list(T, "session", Session, project=project.id) if x.parent == s.id]
    assert {x.agent for x in subs} == {"researcher", "builder"}
    evs = await stack.db.events(T, project.id)
    assert sum(e["type"] == "agent.delegate" for e in evs) == 2


async def test_unknown_tool_and_bad_args_go_back_to_model(stack, project):
    stack.llm.script("Lead", [("nope", {})], [("read_file", {})], "ok")
    s = Session(project=project.id)
    await stack.save_session(T, s)
    await AgentRun(stack, T, project, s, await stack.agent(T, "lead")).run("x")
    tools = [m["content"] for m in await stack.db.messages(T, s.id) if m["role"] == "tool"]
    assert tools[0].startswith("ERROR: unknown tool") and "missing required" in tools[1]


async def test_stop_keeps_transcript_valid(stack, project):
    stack.llm.script("Builder", [("bash", {"command": "sleep 5"})], "never")
    s = Session(project=project.id)
    await stack.save_session(T, s)
    task = asyncio.create_task(AgentRun(stack, T, project, s, await stack.agent(T, "builder")).run("wait"))
    await asyncio.sleep(0.5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    msgs = to_llm(await stack.db.messages(T, s.id))
    call_ids = {c["id"] for m in msgs for c in m.get("tool_calls") or []}
    answered = {m["tool_call_id"] for m in msgs if m["role"] == "tool"}
    assert call_ids == answered


# ───────────────────────────────────────────── orchestrator FSM
async def _run_one(stack, project, task):
    orch = Orchestrator(stack)
    agent = await orch._pick_executor(T, task)
    await orch.run_task(T, task.id, agent, project)
    return await stack.db.get(T, "task", task.id, Task)


async def test_task_passes_on_verify(stack, project):
    t = Task(project=project.id, title="create ok file", verify="test -f ok.txt")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", [("write_file", {"path": "ok.txt", "content": "1"})], "Created ok.txt")
    stack.llm.script("Reviewer", '{"verdict": "fail", "feedback": "nitpick", "lesson": "verify beats opinions"}')
    t = await _run_one(stack, project, t)
    assert t.status == "done"  # verify exit 0 outranks the reviewer's fail
    assert t.attempts[0].verify_exit == 0
    lessons = await stack.memory.search(T, project.id, "verify opinions", kinds=["lesson"])
    assert lessons and "verify beats opinions" in lessons[0][0].text


async def test_task_retries_then_troubleshoots_then_blocks(stack, project):
    await stack.patch_settings(T, {"orchestrator": {"max_attempts": 2, "troubleshoot_rounds": 1}})
    t = Task(project=project.id, title="impossible", verify="false")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", "tried", "tried again")
    stack.llm.script("Reviewer", '{"verdict":"fail","feedback":"still broken"}', '{"verdict":"fail","feedback":"still broken"}')
    stack.llm.script("Troubleshooter", '{"action":"block","diagnosis":"needs creds","question":"Provide the API key?"}')
    t = await _run_one(stack, project, t)
    assert t.status == "pending" and t.attempts[0].verdict == "fail"
    t = await _run_one(stack, project, t)
    assert t.status == "blocked"
    assert t.question == "Provide the API key?"
    assert len(t.attempts) == 2 and t.troubleshoot_rounds == 1
    transitions = [e["data"]["to"] for e in reversed(await stack.db.events(T, project.id)) if e["type"] == "task.transition"]
    assert transitions == ["active", "evaluating", "pending", "active", "evaluating", "troubleshooting", "blocked"]


async def test_planner_creates_tasks_and_achieves(stack, project):
    g = Goal(project=project.id, title="Ship it", success=["README exists"])
    await stack.db.put(T, "goal", g, project=project.id)
    stack.llm.script("Planner", '{"assessment":"nothing yet","progress":10,"status":"continue","tasks":['
                                '{"title":"Write README","description":"d","verify":"test -f README.md","assignee":"Builder"},'
                                '{"title":"Second","description":"d","verify":""}]}')
    orch = Orchestrator(stack)
    await orch.plan_goal(T, g.id, project)
    tasks = [t for t in await stack.db.list(T, "task", Task, project=project.id) if t.goal == g.id]
    assert [t.title for t in tasks] == ["Write README", "Second"]
    assert tasks[0].assignee == "builder" and tasks[0].source == "planner"
    g = await stack.db.get(T, "goal", g.id, Goal)
    assert g.progress == 10 and g.tasks_today == 2
    stack.llm.script("Planner", '{"assessment":"all good","progress":100,"status":"achieved","tasks":[]}')
    await orch.plan_goal(T, g.id, project)
    g = await stack.db.get(T, "goal", g.id, Goal)
    assert g.status == "achieved" and g.progress == 100


async def test_scheduler_respects_parallel_limit(stack, project):
    await stack.patch_settings(T, {"orchestrator": {"max_parallel_tasks": 1}})
    for i in range(3):
        await stack.db.put(T, "task", Task(project=project.id, title=f"t{i}"), project=project.id)
    orch = Orchestrator(stack)
    gate = asyncio.Event()

    async def slow(*a, **k):
        await gate.wait()

    orch.run_task = slow  # type: ignore[method-assign]
    await orch.tick(T)
    await orch.tick(T)
    assert len(orch.running) == 1
    gate.set()
    await asyncio.sleep(0.05)
    assert len(orch.running) == 0


async def test_run_does_not_clobber_concurrent_title_change(stack, project):
    s = Session(project=project.id, title="first line")
    await stack.save_session(T, s)
    stack.llm.script("Lead", [("todo_write", {"todos": [{"text": "a", "status": "active"}]})], "ok")
    run = AgentRun(stack, T, project, s, await stack.agent(T, "lead"))
    await stack.touch_session(T, s.id, title="Generated title")  # e.g. the small model naming the chat
    await run.run("go")
    fresh = await stack.session(T, s.id)
    assert fresh.title == "Generated title" and fresh.plan == [{"text": "a", "status": "active"}]
