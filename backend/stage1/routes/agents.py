"""agents routes."""


from __future__ import annotations

from fastapi import Body, FastAPI, HTTPException, Request

from ..config import BootConfig
from ..core import Stack
from ..models import (
    AgentProfile,
)
from ..team import default_team
from ..templates import TEMPLATES


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, get_or_404, changed = h.T, h.get_or_404, h.changed

    # ───────────────────────────────────────────── agents
    @app.get("/api/agents")
    async def agents(request: Request):
        return await stack.agents(T(request))

    @app.get("/api/team/export")
    async def export_team(request: Request):
        """The agent team as a shareable bundle (no secrets; built-ins are included so their tweaks travel too)."""
        agents = await stack.agents(T(request))
        return {"stage1_team": 1, "agents": [a.model_dump() for a in agents],
                "flow": (await stack.settings(T(request))).flow.model_dump()}

    @app.get("/api/team/templates")
    async def team_templates(request: Request):
        have = {a.id for a in await stack.agents(T(request))}
        return [{"id": k, "title": v["title"], "description": v["description"], "agents": [a.name for a in v["agents"]],
                 "installed": all(a.id in have for a in v["agents"])} for k, v in TEMPLATES.items()]

    @app.post("/api/team/templates/{tid}")
    async def apply_template(request: Request, tid: str):
        tpl = TEMPLATES.get(tid)
        if not tpl:
            raise HTTPException(404, "unknown template")
        tenant = T(request)
        added = []
        for a in tpl["agents"]:
            if not await stack.db.get(tenant, "agent", a.id, AgentProfile):
                await stack.db.put(tenant, "agent", a.model_copy())
                added.append(a.name)
        await changed(tenant, None, "agents")
        return {"added": added}

    @app.post("/api/team/import")
    async def import_team(request: Request, body: dict = Body(...)):
        tenant = T(request)
        if body.get("stage1_team") != 1 or not isinstance(body.get("agents"), list):
            raise HTTPException(400, "not a STAGE-1 team bundle")
        added, updated = [], []
        for raw in body["agents"]:
            a = AgentProfile.model_validate(raw)
            old = await stack.db.get(tenant, "agent", a.id, AgentProfile)
            if old and old.builtin:
                a.role, a.builtin = old.role, True  # built-in roles are wired into the orchestrator
            elif a.builtin and not old:
                a.builtin = False
            await stack.db.put(tenant, "agent", a)
            (updated if old else added).append(a.name)
        if isinstance(body.get("flow"), dict) and body.get("apply_flow"):
            await stack.patch_settings(tenant, {"flow": body["flow"]})
        await changed(tenant, None, "agents")
        return {"added": added, "updated": updated}

    @app.post("/api/agents")
    async def create_agent(request: Request, body: dict = Body(...)):
        tenant = T(request)
        body.pop("builtin", None)
        a = AgentProfile.model_validate({k: v for k, v in body.items() if k != "id"})
        if not a.name.strip():
            raise HTTPException(400, "name required")
        if await stack.agent(tenant, a.name):
            raise HTTPException(409, "an agent with this name exists")
        await stack.db.put(tenant, "agent", a)
        await changed(tenant, None, "agents")
        return a

    @app.patch("/api/agents/{aid}")
    async def edit_agent(request: Request, aid: str, body: dict = Body(...)):
        tenant = T(request)
        a = await get_or_404(tenant, "agent", aid, AgentProfile)
        body.pop("id", None)
        body.pop("builtin", None)
        if a.builtin:
            body.pop("role", None)  # built-in roles are wired into the orchestrator
        a = AgentProfile.model_validate({**a.model_dump(), **body})
        await stack.db.put(tenant, "agent", a)
        await changed(tenant, None, "agents")
        return a

    @app.delete("/api/agents/{aid}")
    async def delete_agent(request: Request, aid: str):
        tenant = T(request)
        a = await get_or_404(tenant, "agent", aid, AgentProfile)
        if a.builtin:
            raise HTTPException(400, "built-in agents can be disabled but not deleted")
        await stack.db.delete(tenant, "agent", aid)
        await changed(tenant, None, "agents")
        return {"ok": True}

    @app.post("/api/agents/{aid}/reset")
    async def reset_agent(request: Request, aid: str):
        tenant = T(request)
        d = next((a for a in default_team() if a.id == aid), None)
        if not d:
            raise HTTPException(404, "not a built-in agent")
        await stack.db.put(tenant, "agent", d)
        await changed(tenant, None, "agents")
        return d

    @app.get("/api/team/live")
    async def team_live(request: Request):
        tenant = T(request)
        return {"runs": stack.runs.live(tenant),
                "orchestrator": stack.orchestrator.status(tenant) if stack.orchestrator else {"state": "disabled"}}

    @app.get("/api/events")
    async def events(request: Request, project: str | None = None, limit: int = 200, before: int | None = None):
        return await stack.db.events(T(request), project, min(limit, 1000), before)
