"""system routes."""


from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from fastapi import Body, FastAPI, Request
from fastapi.responses import JSONResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from .. import __version__, vision
from ..auth import create_api_key
from ..comfy import Comfy
from ..config import BootConfig, resolve_sandbox_mode
from ..core import Stack
from ..models import (
    ApiKey,
    Task,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, get_or_404, open_mode, resolve, bearer = h.T, h.get_or_404, h.open_mode, h.resolve, h.bearer

    # ───────────────────────────────────────────── health & metrics
    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/readyz")
    async def readyz():
        try:
            await stack.db.kv_get("ping")
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"ok": False, "db": str(e)}, 503)
        return {"ok": True, "bus": stack.bus.name, "bus_healthy": stack.bus.healthy}

    @app.get("/metrics")
    async def metrics():
        return Response(generate_latest(), media_type=CONTENT_TYPE_LATEST)

    @app.get("/api/auth/check")
    async def auth_check(request: Request):
        if open_mode():
            return {"required": False, "ok": True}
        r = await resolve(bearer(request))
        return {"required": True, "ok": bool(r), "tenant": r[0] if r else None, "member": r[1] if r else None}

    # ───────────────────────────────────────────── status
    @app.get("/api/status")
    async def status(request: Request, project: str | None = None):
        tenant = T(request)
        s = await stack.settings(tenant)
        models = await stack.llm.list_models(s)
        out: dict[str, Any] = {
            "version": __version__, "tenant": tenant, "uptime": time.time() - stack.started,
            "bus": {"kind": stack.bus.name, "healthy": stack.bus.healthy},
            "database": "postgresql" if "postgres" in boot.database_url else "sqlite",
            "sandbox": resolve_sandbox_mode(s.sandbox.mode),
            "ocr": await asyncio.to_thread(vision.capabilities),
            "comfy": await Comfy(s.comfy, stack.llm.client).alive() if s.comfy.enabled else {"ok": False, "error": "turned off"},
            "providers": {pid: {"ok": v["ok"], "count": len(v["models"]), "error": v.get("error")} for pid, v in models.items()},
            "models": s.models.model_dump(),
            "orchestrator": stack.orchestrator.status(tenant) if stack.orchestrator else {"state": "disabled"},
            "live": stack.runs.live(tenant), "mcp": stack.mcp.status(tenant), "mcp_available": stack.mcp.available(),
        }
        if project:
            tasks = await stack.db.list(tenant, "task", Task, project=project)
            out["tasks"] = {k: sum(t.status == k for t in tasks) for k in
                            ("proposed", "pending", "active", "evaluating", "troubleshooting", "done", "failed", "blocked")}
        return out

    # ───────────────────────────────────────────── settings, models, usage, keys
    @app.get("/api/settings")
    async def settings(request: Request):
        s = await stack.settings(T(request))
        d = s.model_dump()
        for p in d["providers"]:  # never send literal secrets back to the browser
            k = p.get("api_key")
            p["has_key"] = bool(k and (not k.startswith("$") or os.environ.get(k[1:])))
            if k and not k.startswith("$"):
                p["api_key"] = "••••" + k[-4:]
        return d

    @app.patch("/api/settings")
    async def patch_settings(request: Request, body: dict = Body(...)):
        tenant = T(request)
        if "providers" in body:
            cur = {p.id: p for p in (await stack.settings(tenant)).providers}
            for p in body["providers"]:
                p.pop("has_key", None)
                k = p.get("api_key")
                if k and k.startswith("••••") and p.get("id") in cur:
                    p["api_key"] = cur[p["id"]].api_key  # unchanged masked key
        s = await stack.patch_settings(tenant, body)
        return {"ok": True, "models": s.models}

    @app.get("/api/models")
    async def models(request: Request, refresh: bool = False):
        return await stack.llm.list_models(await stack.settings(T(request)), refresh)

    @app.get("/api/usage")
    async def usage_(request: Request, project: str | None = None, days: int = 30):
        return await stack.db.usage_summary(T(request), time.time() - days * 86400, project)

    @app.get("/api/audit")
    async def audit(request: Request, limit: int = 200, before: int | None = None):
        """Who changed what: settings, members, keys, agents, extensions, approvals (admins only)."""
        return await stack.db.events(T(request), None, min(limit, 500), before, type_="audit")

    @app.get("/api/keys")
    async def keys(request: Request):
        return [k.model_dump(exclude={"hash"}) for k in await stack.db.list(T(request), "apikey", ApiKey)]

    @app.post("/api/keys")
    async def new_key(request: Request, body: dict = Body(...)):
        raw = await create_api_key(stack, T(request), str(body.get("name", "key"))[:60], body.get("expires_days"))
        return {"key": raw, "note": "store it now: it is not shown again"}

    @app.delete("/api/keys/{kid}")
    async def del_key(request: Request, kid: str):
        tenant = T(request)
        k = await get_or_404(tenant, "apikey", kid, ApiKey)
        await stack.db.delete(tenant, "apikey", kid)
        await stack.db.kv_set(f"apikey:{k.hash}", None)
        return {"ok": True}
