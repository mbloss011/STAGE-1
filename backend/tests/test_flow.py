"""STAGE-1 flow control and multi-user workspaces."""

from __future__ import annotations

import asyncio

import httpx

from aistack.agent import AgentRun
from aistack.api import create_app
from aistack.core import DEFAULT_TENANT as T
from aistack.models import AgentProfile, Session, Task
from aistack.orchestrator import Orchestrator


def tool_names(stack_calls, agent: str) -> list[list[str]]:
    """The tool results an agent saw, per LLM call (last message content)."""
    return [m[-1].get("content", "") for a, m in stack_calls if a == agent]


async def run_agent(stack, project, agent_id: str, prompt: str = "go") -> tuple[str, Session]:
    s = Session(project=project.id, agent=agent_id)
    await stack.save_session(T, s)
    out = await AgentRun(stack, T, project, s, await stack.agent(T, agent_id)).run(prompt)
    return out, s


async def tool_results(stack, s: Session) -> list[str]:
    return [m["content"] for m in await stack.db.messages(T, s.id) if m["role"] == "tool"]


# ───────────────────────────────────────────── role boundaries
async def test_lead_coordinates_instead_of_building(stack, project):
    stack.llm.script("Lead", [("write_file", {"path": "x.txt", "content": "1"}), ("web_fetch", {"url": "https://x"})], "ok")
    _, s = await run_agent(stack, project, "lead")
    res = await tool_results(stack, s)
    assert all(r.startswith("ERROR: unknown tool") for r in res)
    system = next(m for a, m in stack.llm.calls if a == "Lead")[0]["content"]
    assert "plan_work" in system and "Researcher" in system


async def test_lead_hands_on_setting_restores_editing(stack, project):
    await stack.patch_settings(T, {"flow": {"lead_hands_on": True}})
    stack.llm.script("Lead", [("write_file", {"path": "x.txt", "content": "1"})], "ok")
    _, s = await run_agent(stack, project, "lead")
    assert (await tool_results(stack, s))[0].startswith("created x.txt")


async def test_builder_can_ask_researcher_but_not_planner(stack, project):
    stack.llm.script("Builder", [("delegate", {"agent": "Researcher", "task": "how does X work?"}),
                                 ("delegate", {"agent": "Planner", "task": "plan it"})], "done")
    stack.llm.script("Researcher", "X works like Y.")
    _, s = await run_agent(stack, project, "builder")
    res = await tool_results(stack, s)
    assert any("X works like Y." in r for r in res)
    assert any("flow control" in r and "planner" in r for r in res)


async def test_builder_research_budget_nudges_then_refuses(stack, project):
    await stack.patch_settings(T, {"flow": {"research_budget": 2, "research_hard_limit": 3}})
    reads = [[("list_files", {})] for _ in range(4)]
    stack.llm.script("Builder", *reads, "done")
    _, s = await run_agent(stack, project, "builder")
    res = await tool_results(stack, s)
    assert "[flow]" not in res[0] and "[flow]" in res[1]
    assert res[3].startswith("ERROR: flow control") and "Researcher" in res[3]


async def test_builder_write_resets_research_budget(stack, project):
    await stack.patch_settings(T, {"flow": {"research_budget": 0, "research_hard_limit": 2}})
    stack.llm.script("Builder", [("list_files", {})], [("list_files", {})],
                     [("write_file", {"path": "a.txt", "content": "1"})], [("list_files", {})], "done")
    _, s = await run_agent(stack, project, "builder")
    assert not any(r.startswith("ERROR") for r in await tool_results(stack, s))


async def test_lead_limited_to_one_direct_task(stack, project):
    stack.llm.script("Lead", [("create_task", {"title": "one"})], [("create_task", {"title": "two"})], "ok")
    _, s = await run_agent(stack, project, "lead")
    res = await tool_results(stack, s)
    assert res[0].startswith("queued task") and "plan_work" in res[1]
    assert [t.title for t in await stack.db.list(T, "task", Task, project=project.id)] == ["one"]


async def test_strict_off_allows_everything(stack, project):
    await stack.patch_settings(T, {"flow": {"strict": False}})
    stack.llm.script("Lead", [("create_task", {"title": "one"})], [("create_task", {"title": "two"})], "ok")
    await run_agent(stack, project, "lead")
    assert len(await stack.db.list(T, "task", Task, project=project.id)) == 2


# ───────────────────────────────────────────── plan_work: the Planner plans, not the Lead
async def test_plan_work_runs_planner_and_queues_ordered_tasks(stack, project):
    stack.llm.script("Lead", [("plan_work", {"objective": "Add auth", "context": "FastAPI app"})], "Queued.")
    stack.llm.script("Planner", '{"summary": "research then build then test", "tasks": ['
                                '{"title": "Find auth lib", "assignee": "Researcher"},'
                                '{"title": "Build login", "research": "Which session store?", "verify": "true", "after": [1]},'
                                '{"title": "Test login", "assignee": "Tester", "after": [2]}]}')
    await run_agent(stack, project, "lead")
    tasks = {t.title: t for t in await stack.db.list(T, "task", Task, project=project.id)}
    assert set(tasks) == {"Find auth lib", "Build login", "Test login"}
    assert tasks["Find auth lib"].assignee == "researcher" and tasks["Test login"].assignee == "tester"
    assert tasks["Build login"].depends_on == [tasks["Find auth lib"].id]
    assert tasks["Test login"].depends_on == [tasks["Build login"].id]
    assert tasks["Build login"].research == "Which session store?" and tasks["Build login"].source == "planner"


async def test_plans_can_need_approval(stack, project):
    await stack.patch_settings(T, {"flow": {"plans_need_approval": True}})
    stack.llm.script("Lead", [("plan_work", {"objective": "x"})], "ok")
    stack.llm.script("Planner", '{"summary": "s", "tasks": [{"title": "a"}]}')
    await run_agent(stack, project, "lead")
    assert [t.status for t in await stack.db.list(T, "task", Task, project=project.id)] == ["proposed"]


# ───────────────────────────────────────────── orchestrator stages
async def _run(stack, project, t):
    orch = Orchestrator(stack)
    agent = await orch._pick_executor(T, t)
    await orch.run_task(T, t.id, agent, project)
    return await stack.db.get(T, "task", t.id, Task)


def transitions(events) -> list[str]:
    return [e["data"]["to"] for e in reversed(events) if e["type"] == "task.transition"]


async def test_research_stage_feeds_the_builder(stack, project):
    t = Task(project=project.id, title="use the API", research="What is the endpoint?", verify="true")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Researcher", "The endpoint is /v2/things.")
    stack.llm.script("Builder", "Built it.")
    stack.llm.script("Reviewer", '{"verdict": "pass", "feedback": ""}')
    t = await _run(stack, project, t)
    assert t.status == "done" and "/v2/things" in t.findings
    builder_prompt = next(m for a, m in stack.llm.calls if a == "Builder")[-1]["content"]
    assert "Research findings" in builder_prompt and "/v2/things" in builder_prompt
    assert transitions(await stack.db.events(T, project.id))[:2] == ["researching", "active"]


async def test_tester_fails_task_without_verify_and_adds_one(stack, project):
    t = Task(project=project.id, title="make it work")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Builder", "Done, trust me.")
    stack.llm.script("Tester", '{"verdict": "fail", "evidence": "ran it", "failures": "crashes on empty input", '
                               '"verify": "test -f works.txt"}')
    t = await _run(stack, project, t)
    assert t.status == "pending"
    assert "crashes on empty input" in t.attempts[0].feedback
    assert t.verify == "test -f works.txt" and t.attempts[0].verify_exit == 1
    assert "testing" in transitions(await stack.db.events(T, project.id))
    assert not any(a == "Reviewer" for a, _ in stack.llm.calls)  # tester failure skips the review


async def test_tester_skipped_when_task_has_verify(stack, project):
    t = Task(project=project.id, title="x", verify="true")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Reviewer", '{"verdict": "pass"}')
    t = await _run(stack, project, t)
    assert t.status == "done" and not any(a == "Tester" for a, _ in stack.llm.calls)


async def test_troubleshooter_called_early(stack, project):
    await stack.patch_settings(T, {"orchestrator": {"max_attempts": 3, "troubleshoot_after": 1}})
    t = Task(project=project.id, title="broken", verify="false")
    await stack.db.put(T, "task", t, project=project.id)
    stack.llm.script("Troubleshooter", '{"action": "retry", "diagnosis": "missing dep", "guidance": "install it"}')
    t = await _run(stack, project, t)
    assert t.status == "pending" and t.troubleshoot_rounds == 1 and len(t.attempts) == 1
    assert any("install it" in n for n in t.notes)


async def test_dependencies_hold_and_block(stack, project):
    a = Task(project=project.id, title="a", status="pending")
    b = Task(project=project.id, title="b", depends_on=[a.id])
    for x in (a, b):
        await stack.db.put(T, "task", x, project=project.id)
    orch = Orchestrator(stack)
    started: list[str] = []

    async def fake(tenant, tid, agent, project):
        started.append(tid)

    orch.run_task = fake  # type: ignore[method-assign]
    await orch.tick(T)
    await asyncio.sleep(0.05)
    assert started == [a.id]
    a.status = "failed"
    await stack.db.put(T, "task", a, project=project.id)
    await orch.tick(T)
    b2 = await stack.db.get(T, "task", b.id, Task)
    assert b2.status == "blocked" and "depends on" in b2.question


async def test_builtin_researcher_migrates_to_researcher_role(stack):
    r = await stack.agent(T, "researcher")
    r.role = "specialist"
    b = await stack.agent(T, "builder")
    b.tools = ["*", "!create_task", "!delegate"]
    for x in (r, b):
        await stack.db.put(T, "agent", x)
    stack._seeded.discard(T)
    await stack.ensure_tenant(T)
    assert (await stack.agent(T, "researcher")).role == "researcher"
    assert "!delegate" not in (await stack.agent(T, "builder")).tools
    assert await stack.agent(T, "tester")


# ───────────────────────────────────────────── multi-user workspaces
async def test_members_roles_and_attribution(stack, boot):
    boot.host, boot.auth_token = "0.0.0.0", "admin-token"
    app = create_app(boot, stack)
    admin = {"authorization": "Bearer admin-token"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://server") as c:
        r = (await c.post("/api/members", json={"name": "Dana", "role": "member"}, headers=admin)).json()
        dana = {"authorization": f"Bearer {r['token']}"}
        v = (await c.post("/api/members", json={"name": "Vic", "role": "viewer"}, headers=admin)).json()
        vic = {"authorization": f"Bearer {v['token']}"}
        me = (await c.get("/api/me", headers=dana)).json()
        assert me["member"]["name"] == "Dana" and me["member"]["role"] == "member"
        assert "hash" not in r["member"]

        # members work; admins configure
        assert (await c.patch("/api/settings", json={"workspace": {"name": "x"}}, headers=dana)).status_code == 403
        assert (await c.post("/api/members", json={"name": "Eve"}, headers=dana)).status_code == 403
        pid = (await c.get("/api/projects", headers=dana)).json()[0]["id"]
        # viewers only read
        assert (await c.post("/api/sessions", json={"project": pid}, headers=vic)).status_code == 403
        assert (await c.get("/api/tasks", params={"project": pid}, headers=vic)).status_code == 200

        s = (await c.post("/api/sessions", json={"project": pid}, headers=dana)).json()
        assert s["created_by"] == me["member"]["id"]
        stack.llm.script("Lead", "Hi Dana.")
        await c.post(f"/api/sessions/{s['id']}/messages", json={"text": "hello"}, headers=dana)
        for _ in range(50):
            await asyncio.sleep(0.02)
            d = (await c.get(f"/api/sessions/{s['id']}", headers=dana)).json()
            if not d["running"] and len(d["messages"]) >= 2:
                break
        assert d["messages"][0]["by_name"] == "Dana"
        lead_saw = next(m for a, m in stack.llm.calls if a == "Lead")[-1]["content"]
        assert lead_saw == "[Dana] hello"

        t = (await c.post("/api/tasks", json={"project": pid, "title": "x", "proposed": True}, headers=dana)).json()
        assert t["created_by"] == me["member"]["id"]

        # removing a member revokes the token
        await c.delete(f"/api/members/{r['member']['id']}", headers=admin)
        assert (await c.get("/api/me", headers=dana)).status_code == 401


async def test_viewer_chat_setting(stack, boot):
    boot.host, boot.auth_token = "0.0.0.0", "admin-token"
    app = create_app(boot, stack)
    admin = {"authorization": "Bearer admin-token"}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://server") as c:
        v = (await c.post("/api/members", json={"name": "Vic", "role": "viewer"}, headers=admin)).json()
        await c.patch("/api/settings", json={"workspace": {"allow_viewer_chat": True}}, headers=admin)
        pid = (await c.get("/api/projects", headers=admin)).json()[0]["id"]
        r = await c.post("/api/sessions", json={"project": pid}, headers={"authorization": f"Bearer {v['token']}"})
        assert r.status_code == 200


async def test_presence_tracks_members(stack):
    await stack.presence_join(T, "c1", {"id": "u1", "name": "Dana", "role": "member"})
    await stack.presence_join(T, "c2", {"id": "u1", "name": "Dana", "role": "member"})
    await stack.presence_view(T, "c2", "p1", "s1")
    assert [p["name"] for p in stack.online(T)] == ["Dana"]
    await stack.presence_leave(T, "c1")
    await stack.presence_leave(T, "c2")
    assert stack.online(T) == []


def test_custom_agent_roles_valid():
    AgentProfile(name="QA", role="tester")
    AgentProfile(name="Scout", role="researcher")
