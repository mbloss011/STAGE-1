"""HTTP + WebSocket API and the static web UI."""

from __future__ import annotations

import secrets
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace
from typing import Any
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse

from . import __version__
from .auth import AUDITED, LOCAL_OWNER, LOOPBACK_HOSTS, STATIC, can, create_api_key, create_member, hash_key, public_member  # noqa: F401
from .config import BootConfig
from .core import DEFAULT_TENANT, Stack
from .models import (
    ApiKey,
    Member,
    Project,
)
from .observability import HTTP_REQUESTS
from .routes import agents, extensions, knowledge, live, projects, sessions, system, work, workspace


def create_app(boot: BootConfig | None = None, stack: Stack | None = None) -> FastAPI:
    boot = boot or BootConfig.from_env()
    stack = stack or Stack(boot)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await stack.start()
        yield
        await stack.stop()

    app = FastAPI(title="STAGE-1", version=__version__, lifespan=lifespan, docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.stack = stack

    # ───────────────────────────────────────────── auth & request guard
    seen: dict[str, float] = {}

    async def resolve(token: str | None) -> tuple[str, dict] | None:
        """A token -> (workspace, principal). Principals are members, or synthetic ones for the admin token / API keys."""
        if not token:
            return None
        if boot.auth_token and secrets.compare_digest(token, boot.auth_token):
            return DEFAULT_TENANT, {"id": "admin", "name": "Admin", "role": "owner", "color": "#22d3ee", "synthetic": True}
        h = hash_key(token)
        hit = await stack.db.kv_get(f"member:{h}")
        if hit:
            m = await stack.db.get(hit["tenant"], "member", hit["id"], Member)
            if not m or m.disabled or m.hash != h or (m.expires and m.expires < time.time()):
                return None
            if time.time() - seen.get(m.id, 0) > 60:  # last_seen, at most once a minute
                seen[m.id] = m.last_seen = time.time()
                await stack.db.put(hit["tenant"], "member", m)
            return hit["tenant"], {"id": m.id, "name": m.name, "role": m.role, "color": m.color}
        hit = await stack.db.kv_get(f"apikey:{h}")
        if hit:
            k = await stack.db.get(hit["tenant"], "apikey", hit["id"], ApiKey)
            if k and k.expires and k.expires < time.time():
                return None
            return hit["tenant"], {"id": f"key:{hit['id']}", "name": "API key", "role": "admin", "color": "#94a3b8",
                                   "synthetic": True}
        return None

    def open_mode() -> bool:
        return boot.loopback and not boot.auth_token

    def bearer(request: Request) -> str | None:
        auth = request.headers.get("authorization", "")
        return auth[7:] if auth.lower().startswith("bearer ") else request.query_params.get("token")

    @app.middleware("http")
    async def guard(request: Request, call_next):
        path = request.url.path
        if path.startswith("/api/") or path == "/ws":
            host = (request.headers.get("host") or "").rsplit(":", 1)[0]
            principal = None
            if open_mode():
                # loopback without a token: block DNS rebinding and cross-site requests
                if host not in LOOPBACK_HOSTS:
                    return JSONResponse({"detail": "bad host"}, 403)
                origin = request.headers.get("origin")
                if origin and urlparse(origin).hostname not in LOOPBACK_HOSTS:
                    return JSONResponse({"detail": "cross-origin request blocked"}, 403)
                # a member token still identifies who is at the keyboard
                principal = await resolve(bearer(request)) or (DEFAULT_TENANT, LOCAL_OWNER)
            elif path not in ("/api/auth/check",):
                principal = await resolve(bearer(request))
                if not principal:
                    return JSONResponse({"detail": "unauthorized"}, 401)
            if principal:
                request.state.tenant, request.state.member = principal
                await stack.ensure_tenant(request.state.tenant)
                viewer_chat = (await stack.settings(request.state.tenant)).workspace.allow_viewer_chat
                if not can(principal[1]["role"], request.method, path, viewer_chat):
                    return JSONResponse({"detail": f"your role ({principal[1]['role']}) cannot do this"}, 403)
        response = await call_next(request)
        if (request.method not in ("GET", "HEAD", "OPTIONS") and path.startswith(AUDITED) and response.status_code < 400
                and getattr(request.state, "tenant", None)):
            m = getattr(request.state, "member", {})
            await stack.db.add_event(request.state.tenant, None, "audit", m.get("id"),
                                     {"who": m.get("name", "?"), "role": m.get("role", ""), "method": request.method,
                                      "path": path, "status": response.status_code,
                                      "ip": request.client.host if request.client else ""})
        if path.startswith("/api/"):
            route = request.scope.get("route")
            HTTP_REQUESTS.labels(request.method, getattr(route, "path", "other"), str(response.status_code)).inc()
        return response

    def M(request: Request) -> dict:
        return getattr(request.state, "member", LOCAL_OWNER)

    def who(request: Request) -> str:
        """Attribution for records a human creates."""
        return M(request).get("id", "user")

    def actor(request: Request) -> dict | None:
        """The member to hand to agents (None in single-user local mode, so prompts stay unprefixed)."""
        m = M(request)
        return None if m.get("synthetic") else m

    def T(request: Request) -> str:
        return request.state.tenant

    async def P(tenant: str, pid: str) -> Project:
        try:
            return await stack.project(tenant, pid)
        except KeyError:
            raise HTTPException(404, "project not found")

    async def get_or_404(tenant: str, kind: str, oid: str, model: Any) -> Any:
        obj = await stack.db.get(tenant, kind, oid, model)
        if not obj:
            raise HTTPException(404, f"{kind} not found")
        return obj

    async def changed(tenant: str, project: str | None, what: str, **extra: Any) -> None:
        await stack.emit(tenant, project, "changed", {"what": what, **extra})

    h = SimpleNamespace(T=T, P=P, M=M, who=who, actor=actor, get_or_404=get_or_404, changed=changed, open_mode=open_mode, resolve=resolve, bearer=bearer)
    for mod in (system, workspace, projects, agents, sessions, work, knowledge, extensions, live):
        mod.register(app, stack, boot, h)

    # ───────────────────────────────────────────── static UI
    @app.get("/{full:path}", include_in_schema=False)
    async def spa(full: str):
        if full.startswith(("api/", "ws")):
            raise HTTPException(404)
        f = (STATIC / full).resolve()
        if full and f.is_file() and str(f).startswith(str(STATIC.resolve())):
            headers = {"Cache-Control": "public, max-age=31536000, immutable"} if full.startswith("assets/") else {}
            return FileResponse(f, headers=headers)
        index = STATIC / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return PlainTextResponse("STAGE-1 API is running. Build the UI with `make ui` (frontend/).", 200)

    return app
