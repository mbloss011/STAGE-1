"""extensions routes."""


from __future__ import annotations

import asyncio
import json

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile

from ..config import BootConfig
from ..core import Stack
from ..models import (
    Hook,
    McpServer,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, P, get_or_404, changed = h.T, h.P, h.get_or_404, h.changed

    # ───────────────────────────────────────────── skills
    @app.get("/api/skills")
    async def skills(request: Request, project: str | None = None):
        tenant = T(request)
        pp = (await P(tenant, project)).path if project else None
        return [{"name": s.name, "description": s.description, "scope": s.scope, "files": s.files(),
                 "path": str(s.path)} for s in stack.skills.list(pp)]

    @app.get("/api/skills/{name}")
    async def skill(request: Request, name: str, project: str | None = None):
        tenant = T(request)
        pp = (await P(tenant, project)).path if project else None
        s = stack.skills.get(name, pp)
        if not s:
            raise HTTPException(404, "no such skill")
        return {"name": s.name, "description": s.description, "scope": s.scope, "files": s.files(),
                "text": (s.path / "SKILL.md").read_text(errors="replace")}

    @app.put("/api/skills")
    async def save_skill(request: Request, body: dict = Body(...)):
        tenant = T(request)
        pp = (await P(tenant, body["project"])).path if body.get("project") else None
        try:
            s = stack.skills.save(body["text"], body.get("scope", "global"), pp)
        except ValueError as e:
            raise HTTPException(400, str(e))
        await changed(tenant, None, "skills")
        return {"name": s.name}

    @app.delete("/api/skills/{name}")
    async def delete_skill(request: Request, name: str, project: str | None = None):
        tenant = T(request)
        pp = (await P(tenant, project)).path if project else None
        try:
            deleted = stack.skills.delete(name, pp)
        except ValueError as e:
            raise HTTPException(400, str(e))
        if not deleted:
            raise HTTPException(404, "no such skill")
        await changed(tenant, None, "skills")
        return {"ok": True}

    @app.post("/api/skills/upload")
    async def upload_skill(request: Request, file: UploadFile = File(...), scope: str = Form("global"),
                           project: str = Form("")):
        tenant = T(request)
        pp = (await P(tenant, project)).path if project else None
        try:
            names = stack.skills.install_zip(await file.read(), scope, pp)
        except (ValueError, Exception) as e:  # noqa: BLE001
            raise HTTPException(400, str(e))
        await changed(tenant, None, "skills")
        return {"installed": names}

    # ───────────────────────────────────────────── MCP
    @app.get("/api/mcp")
    async def mcp_list(request: Request):
        tenant = T(request)
        st = stack.mcp.status(tenant)
        return [{**s.model_dump(), **st.get(s.id, {"status": "stopped" if not s.enabled else "starting", "tools": [], "error": ""})}
                for s in await stack.db.list(tenant, "mcp", McpServer)]

    async def _mcp_apply(tenant: str, s: McpServer) -> None:
        if s.enabled and stack.mcp.available():
            asyncio.create_task(stack.mcp.start(tenant, s))
        else:
            await stack.mcp.stop(tenant, s.id)

    @app.post("/api/mcp")
    async def mcp_add(request: Request, body: dict = Body(...)):
        tenant = T(request)
        s = McpServer.model_validate({k: v for k, v in body.items() if k != "id"})
        await stack.db.put(tenant, "mcp", s)
        await _mcp_apply(tenant, s)
        return s

    @app.post("/api/mcp/import")
    async def mcp_import(request: Request, body: dict = Body(...)):
        """Accepts a Claude Desktop style {"mcpServers": {...}} block."""
        tenant = T(request)
        raw = body.get("json")
        data = json.loads(raw) if isinstance(raw, str) else raw
        servers = data.get("mcpServers", data) if isinstance(data, dict) else {}
        added = []
        for name, cfg in servers.items():
            s = McpServer(name=name, transport="http" if cfg.get("url") else "stdio", command=cfg.get("command", ""),
                          args=cfg.get("args", []), env=cfg.get("env", {}), url=cfg.get("url", ""),
                          headers=cfg.get("headers", {}))
            await stack.db.put(tenant, "mcp", s)
            await _mcp_apply(tenant, s)
            added.append(s.name)
        return {"added": added}

    @app.patch("/api/mcp/{sid}")
    async def mcp_edit(request: Request, sid: str, body: dict = Body(...)):
        tenant = T(request)
        s = await get_or_404(tenant, "mcp", sid, McpServer)
        s = McpServer.model_validate({**s.model_dump(), **{k: v for k, v in body.items() if k != "id"}})
        await stack.db.put(tenant, "mcp", s)
        await _mcp_apply(tenant, s)
        return s

    @app.delete("/api/mcp/{sid}")
    async def mcp_delete(request: Request, sid: str):
        tenant = T(request)
        await stack.mcp.stop(tenant, sid)
        await stack.db.delete(tenant, "mcp", sid)
        return {"ok": True}

    # ───────────────────────────────────────────── hooks
    @app.get("/api/hooks")
    async def hooks(request: Request):
        return await stack.db.list(T(request), "hook", Hook)

    @app.post("/api/hooks")
    async def hook_add(request: Request, body: dict = Body(...)):
        h = Hook.model_validate({k: v for k, v in body.items() if k != "id"})
        await stack.db.put(T(request), "hook", h)
        return h

    @app.patch("/api/hooks/{hid}")
    async def hook_edit(request: Request, hid: str, body: dict = Body(...)):
        tenant = T(request)
        h = await get_or_404(tenant, "hook", hid, Hook)
        h = Hook.model_validate({**h.model_dump(), **{k: v for k, v in body.items() if k != "id"}})
        await stack.db.put(tenant, "hook", h)
        return h

    @app.delete("/api/hooks/{hid}")
    async def hook_delete(request: Request, hid: str):
        await stack.db.delete(T(request), "hook", hid)
        return {"ok": True}

    @app.post("/api/hooks/{hid}/test")
    async def hook_test(request: Request, hid: str, body: dict = Body(default={})):
        tenant = T(request)
        h = await get_or_404(tenant, "hook", hid, Hook)
        code, out, err = await stack.hooks.exec(h, {"event": h.event, "test": True, **body}, str(boot.home))
        return {"exit": code, "stdout": out[-4000:], "stderr": err[-4000:]}
