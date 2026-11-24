"""work routes."""


from __future__ import annotations

from typing import Any

from fastapi import Body, FastAPI, HTTPException, Request

from ..config import BootConfig
from ..core import Stack
from ..models import (
    Goal,
    Idea,
    JournalEntry,
    Session,
    Task,
    now,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, P, M, who, actor, get_or_404, changed = h.T, h.P, h.M, h.who, h.actor, h.get_or_404, h.changed

    # ───────────────────────────────────────────── tasks
    @app.get("/api/tasks")
    async def tasks(request: Request, project: str):
        ts = await stack.db.list(T(request), "task", Task, project=project)
        return sorted(ts, key=lambda t: -t.updated)

    @app.get("/api/approvals")
    async def list_approvals(request: Request):
        return stack.approvals.list(T(request))

    @app.post("/api/approvals/{aid}")
    async def decide_approval(request: Request, aid: str, body: dict = Body(...)):
        ok = stack.approvals.resolve(T(request), aid, bool(body.get("allow")), by=M(request)["name"], reason=str(body.get("reason", "")))
        if not ok:
            raise HTTPException(404, "no such pending approval (already answered or timed out)")
        return {"ok": True}

    @app.post("/api/tasks")
    async def create_task(request: Request, body: dict = Body(...)):
        tenant = T(request)
        await P(tenant, body["project"])
        t = Task(project=body["project"], title=str(body["title"])[:200], description=body.get("description", ""),
                 verify=body.get("verify", ""), assignee=body.get("assignee", ""), priority=int(body.get("priority", 0)),
                 research=str(body.get("research", "")), depends_on=[str(x) for x in body.get("depends_on") or []],
                 status="proposed" if body.get("proposed") else "pending", source="user", created_by=who(request))
        await stack.db.put(tenant, "task", t, project=t.project)
        await stack.emit(tenant, t.project, "task.created", {"task": t.id, "title": t.title, "by": M(request)["name"]},
                         agent="user", persist=True)
        return t

    @app.patch("/api/tasks/{tid}")
    async def edit_task(request: Request, tid: str, body: dict = Body(...)):
        tenant = T(request)
        t = await get_or_404(tenant, "task", tid, Task)
        for k in ("title", "description", "verify", "assignee", "priority", "research", "depends_on"):
            if k in body:
                setattr(t, k, body[k])
        t.updated = now()
        await stack.db.put(tenant, "task", t, project=t.project)
        await changed(tenant, t.project, "tasks")
        return t

    @app.delete("/api/tasks/{tid}")
    async def delete_task(request: Request, tid: str):
        tenant = T(request)
        t = await get_or_404(tenant, "task", tid, Task)
        if stack.orchestrator:
            await stack.orchestrator.stop_task(tenant, tid)
        await stack.db.delete(tenant, "task", tid)
        await changed(tenant, t.project, "tasks")
        return {"ok": True}

    @app.get("/api/tasks/{tid}/trace")
    async def task_trace(request: Request, tid: str):
        """Everything a task did: its sessions (builder, helpers), the tool calls in order, and what it cost."""
        tenant = T(request)
        t = await get_or_404(tenant, "task", tid, Task)
        sessions = [s for s in await stack.db.list(tenant, "session", Session) if s.id == t.session or s.parent == t.session]
        steps: list[dict] = []
        for s in sessions:
            for m in await stack.db.messages(tenant, s.id):
                if m.get("role") == "assistant":
                    steps.append({"ts": m.get("ts"), "session": s.id, "agent": m.get("agent"), "kind": "say",
                                  "text": (m.get("content") or "")[:600],
                                  "tools": [{"name": c["name"], "arguments": str(c.get("arguments", ""))[:300]} for c in m.get("tool_calls") or []]})
                elif m.get("role") == "tool":
                    steps.append({"ts": m.get("ts"), "session": s.id, "agent": m.get("agent"), "kind": "result",
                                  "tool": m.get("name"), "text": (m.get("content") or "")[:500]})
        steps.sort(key=lambda x: x.get("ts") or 0)
        u = await stack.db.usage_summary(tenant, 0, t.project)
        mine = next((r for r in u.get("by_task", []) if r["key"] == tid), None)
        return {"task": tid, "sessions": [s.id for s in sessions], "steps": steps[-400:],
                "usage": {"prompt": mine["prompt"], "completion": mine["completion"], "calls": mine["calls"]} if mine else None}

    @app.post("/api/tasks/{tid}/action")
    async def task_action(request: Request, tid: str, body: dict = Body(...)):
        tenant = T(request)
        t = await get_or_404(tenant, "task", tid, Task)
        action = body.get("action")
        text = str(body.get("text", "")).strip()
        name = M(request)["name"]
        if text and actor(request):
            text = f"{name}: {text}"
        if action == "approve" and t.status == "proposed":
            t.status = "pending"
        elif action in ("retry", "resume") and t.status in ("failed", "blocked", "cancelled", "done"):
            if text:
                t.notes.append(text)
            t.status, t.question = "pending", ""
            t.attempts, t.troubleshoot_rounds = ([], 0) if action == "retry" else (t.attempts, t.troubleshoot_rounds)
        elif action == "stop":
            if stack.orchestrator and await stack.orchestrator.stop_task(tenant, tid):
                return {"ok": True}
            if t.status in ("pending", "proposed"):
                t.status = "cancelled"
        elif action == "note" and text:
            t.notes.append(text)
            run = stack.runs.active.get(t.session)
            if run:
                await run.steer.put((text, actor(request)))
        else:
            raise HTTPException(400, f"cannot {action} a {t.status} task")
        t.updated = now()
        await stack.db.put(tenant, "task", t, project=t.project)
        await stack.emit(tenant, t.project, "task.transition", {"task": t.id, "title": t.title, "to": t.status,
                                                                "action": action, "by": name}, agent="user", persist=True)
        return t

    # ───────────────────────────────────────────── goals
    @app.get("/api/goals")
    async def goals(request: Request, project: str):
        gs = await stack.db.list(T(request), "goal", Goal, project=project)
        return sorted(gs, key=lambda g: (g.status != "active", -g.updated))

    @app.post("/api/goals")
    async def create_goal(request: Request, body: dict = Body(...)):
        tenant = T(request)
        await P(tenant, body["project"])
        g = Goal(project=body["project"], title=str(body["title"])[:200], vision=body.get("vision", ""),
                 success=[s for s in body.get("success", []) if str(s).strip()], created_by=who(request))
        g.journal.append(JournalEntry(kind="info", text=f"Goal created by {M(request)['name']}."))
        await stack.db.put(tenant, "goal", g, project=g.project)
        await stack.emit(tenant, g.project, "goal.created", {"goal": g.id, "title": g.title, "by": M(request)["name"]},
                         agent="user", persist=True)
        return g

    @app.patch("/api/goals/{gid}")
    async def edit_goal(request: Request, gid: str, body: dict = Body(...)):
        tenant = T(request)
        g = await get_or_404(tenant, "goal", gid, Goal)
        for k in ("title", "vision", "success"):
            if k in body:
                setattr(g, k, body[k])
        g.updated = now()
        await stack.db.put(tenant, "goal", g, project=g.project)
        await changed(tenant, g.project, "goals")
        return g

    @app.delete("/api/goals/{gid}")
    async def delete_goal(request: Request, gid: str):
        tenant = T(request)
        g = await get_or_404(tenant, "goal", gid, Goal)
        await stack.db.delete(tenant, "goal", gid)
        await changed(tenant, g.project, "goals")
        return {"ok": True}

    @app.post("/api/goals/{gid}/action")
    async def goal_action(request: Request, gid: str, body: dict = Body(...)):
        tenant = T(request)
        g = await get_or_404(tenant, "goal", gid, Goal)
        action, text = body.get("action"), str(body.get("text", "")).strip()
        if text and actor(request):
            text = f"{M(request)['name']}: {text}"
        if action == "pause":
            g.status = "paused"
        elif action == "resume":
            if text:
                g.journal.append(JournalEntry(kind="note", text=text))
            g.status, g.question = "active", ""
        elif action == "archive":
            g.status = "archived"
        elif action == "note" and text:
            g.journal.append(JournalEntry(kind="note", text=text))
        elif action == "plan":
            g.status, g.question = "active", ""
            g.updated = 0  # plan first
        else:
            raise HTTPException(400, "unknown action")
        g.updated = now() if action != "plan" else 0
        await stack.db.put(tenant, "goal", g, project=g.project)
        await changed(tenant, g.project, "goals", id=g.id)
        return g

    # ───────────────────────────────────────────── ideas
    @app.get("/api/ideas")
    async def ideas(request: Request, project: str):
        xs = await stack.db.list(T(request), "idea", Idea, project=project)
        return sorted(xs, key=lambda i: (i.status != "new", -i.created))

    @app.post("/api/ideas")
    async def create_idea(request: Request, body: dict = Body(...)):
        tenant = T(request)
        i = Idea(project=body["project"], title=str(body["title"])[:200], detail=body.get("detail", ""),
                 size=body.get("size", "task"), by=who(request))
        await stack.db.put(tenant, "idea", i, project=i.project)
        await changed(tenant, i.project, "ideas")
        return i

    @app.patch("/api/ideas/{iid}")
    async def edit_idea(request: Request, iid: str, body: dict = Body(...)):
        tenant = T(request)
        i = await get_or_404(tenant, "idea", iid, Idea)
        for k in ("title", "detail", "size", "status"):
            if k in body:
                setattr(i, k, body[k])
        await stack.db.put(tenant, "idea", i, project=i.project)
        await changed(tenant, i.project, "ideas")
        return i

    @app.delete("/api/ideas/{iid}")
    async def delete_idea(request: Request, iid: str):
        tenant = T(request)
        i = await get_or_404(tenant, "idea", iid, Idea)
        await stack.db.delete(tenant, "idea", iid)
        await changed(tenant, i.project, "ideas")
        return {"ok": True}

    @app.post("/api/ideas/{iid}/promote")
    async def promote(request: Request, iid: str, body: dict = Body(default={})):
        tenant = T(request)
        i = await get_or_404(tenant, "idea", iid, Idea)
        as_ = body.get("as") or i.size
        if as_ == "goal":
            obj: Any = Goal(project=i.project, title=i.title, vision=i.detail)
            await stack.db.put(tenant, "goal", obj, project=i.project)
        else:
            obj = Task(project=i.project, title=i.title, description=i.detail, source="idea")
            await stack.db.put(tenant, "task", obj, project=i.project)
        i.status = "promoted"
        await stack.db.put(tenant, "idea", i, project=i.project)
        await stack.emit(tenant, i.project, "idea.promoted", {"idea": i.id, "title": i.title, "as": as_}, agent="user",
                         persist=True)
        return {"ok": True, "as": as_, "id": obj.id}

    @app.post("/api/ideas/brainstorm")
    async def brainstorm(request: Request, body: dict = Body(...)):
        tenant = T(request)
        p = await P(tenant, body["project"])
        if not stack.orchestrator:
            raise HTTPException(400, "the orchestrator is disabled")
        out = await stack.orchestrator.brainstorm(tenant, p, int(body.get("n", 3)))
        await changed(tenant, p.id, "ideas")
        return out
