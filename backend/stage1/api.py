"""HTTP + WebSocket API and the static web UI."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import os
import secrets
import shutil
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest
from pydantic import BaseModel

from . import __version__, documents, vision
from .comfy import Comfy
from .config import BootConfig, resolve_sandbox_mode
from .core import DEFAULT_TENANT, Stack
from .models import (
    AgentProfile,
    ApiKey,
    CanvasDoc,
    CanvasVersion,
    Goal,
    Hook,
    Idea,
    JournalEntry,
    McpServer,
    Member,
    Project,
    Session,
    Task,
    now,
)
from .observability import HTTP_REQUESTS, WS_CLIENTS
from .team import default_team
from .tools import IGNORE_DIRS

STATIC = Path(__file__).parent / "web" / "static"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


MEMBER_COLORS = ["#38bdf8", "#f97316", "#a3e635", "#e879f9", "#facc15", "#2dd4bf", "#fb7185", "#818cf8"]
ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2, "owner": 3}
# writes to these need an admin; members run the work, admins configure the workspace
ADMIN_PATHS = ("/api/settings", "/api/keys", "/api/members", "/api/agents", "/api/mcp", "/api/hooks", "/api/skills",
               "/api/projects", "/api/memory/reindex")
LOCAL_OWNER = {"id": "local", "name": "You", "role": "owner", "color": "#22d3ee", "synthetic": True}


def can(role: str, method: str, path: str, viewer_chat: bool = False) -> bool:
    """Workspace permissions: viewers read, members work, admins and owners configure."""
    if method in ("GET", "HEAD", "OPTIONS") or path.startswith("/api/auth/") or path == "/api/me/token":
        return True
    rank = ROLE_RANK.get(role, 0)
    if rank >= ROLE_RANK["admin"]:
        return True
    if rank == ROLE_RANK["viewer"]:
        return viewer_chat and (path == "/api/sessions" or (path.startswith("/api/sessions/") and path.endswith("/messages")))
    return not path.startswith(ADMIN_PATHS)


def public_member(m: Member) -> dict:
    return m.model_dump(exclude={"hash"})


async def create_member(stack: Stack, tenant: str, name: str, role: str = "member", email: str = "") -> tuple[Member, str]:
    raw = "s1m_" + secrets.token_urlsafe(32)
    n = len(await stack.db.list(tenant, "member", Member))
    m = Member(name=name[:60] or "Member", email=email[:120], role=role if role in ROLE_RANK else "member",  # type: ignore[arg-type]
               color=MEMBER_COLORS[n % len(MEMBER_COLORS)], hash=hash_key(raw), prefix=raw[:10])
    await stack.db.put(tenant, "member", m)
    await stack.db.kv_set(f"member:{m.hash}", {"tenant": tenant, "id": m.id})
    return m, raw


async def create_api_key(stack: Stack, tenant: str, name: str) -> str:
    raw = "ask_" + secrets.token_urlsafe(32)
    k = ApiKey(name=name, tenant=tenant, hash=hash_key(raw), prefix=raw[:10])
    await stack.db.put(tenant, "apikey", k)
    await stack.db.kv_set(f"apikey:{k.hash}", {"tenant": tenant, "id": k.id})
    return raw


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
            if not m or m.disabled or m.hash != h:
                return None
            if time.time() - seen.get(m.id, 0) > 60:  # last_seen, at most once a minute
                seen[m.id] = m.last_seen = time.time()
                await stack.db.put(hit["tenant"], "member", m)
            return hit["tenant"], {"id": m.id, "name": m.name, "role": m.role, "color": m.color}
        hit = await stack.db.kv_get(f"apikey:{h}")
        if hit:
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

    # ───────────────────────────────────────────── workspace & members (humans)
    @app.get("/api/me")
    async def me(request: Request):
        s = await stack.settings(T(request))
        return {"member": M(request), "workspace": {"id": T(request), "name": s.workspace.name},
                "open_mode": open_mode()}

    @app.post("/api/me/token")
    async def rotate_my_token(request: Request):
        m = M(request)
        if m.get("synthetic"):
            raise HTTPException(400, "only members have their own token")
        tenant = T(request)
        mem = await get_or_404(tenant, "member", m["id"], Member)
        await stack.db.kv_set(f"member:{mem.hash}", None)
        raw = "s1m_" + secrets.token_urlsafe(32)
        mem.hash, mem.prefix = hash_key(raw), raw[:10]
        await stack.db.put(tenant, "member", mem)
        await stack.db.kv_set(f"member:{mem.hash}", {"tenant": tenant, "id": mem.id})
        return {"token": raw, "note": "store it now: it is not shown again"}

    @app.get("/api/members")
    async def members(request: Request):
        tenant = T(request)
        online = {p["member"]: p for p in stack.online(tenant)}
        return {"members": [{**public_member(m), "online": m.id in online, "where": online.get(m.id)}
                            for m in sorted(await stack.db.list(tenant, "member", Member), key=lambda m: m.created)],
                "online": list(online.values())}

    @app.post("/api/members")
    async def add_member(request: Request, body: dict = Body(...)):
        tenant = T(request)
        role = str(body.get("role", "member"))
        if role == "owner" and M(request)["role"] != "owner":
            raise HTTPException(403, "only an owner can add owners")
        m, raw = await create_member(stack, tenant, str(body.get("name", "")).strip(), role, str(body.get("email", "")))
        await stack.emit(tenant, None, "member.added", {"member": m.id, "name": m.name, "role": m.role,
                                                        "by": M(request)["name"]}, agent="user", persist=True)
        await changed(tenant, None, "members")
        return {"member": public_member(m), "token": raw, "note": "share it with them once: it is not shown again"}

    @app.patch("/api/members/{mid}")
    async def edit_member(request: Request, mid: str, body: dict = Body(...)):
        tenant = T(request)
        m = await get_or_404(tenant, "member", mid, Member)
        me_ = M(request)
        if (m.role == "owner" or body.get("role") == "owner") and me_["role"] != "owner":
            raise HTTPException(403, "only an owner can change owners")
        if body.get("role") and body["role"] != "owner" and m.role == "owner":
            owners = [x for x in await stack.db.list(tenant, "member", Member) if x.role == "owner" and not x.disabled]
            if len(owners) <= 1 and not me_.get("synthetic"):  # the admin token can always recover a workspace
                raise HTTPException(400, "a workspace keeps at least one owner")
        for k in ("name", "email", "color", "disabled"):
            if k in body:
                setattr(m, k, body[k])
        if body.get("role") in ROLE_RANK:
            m.role = body["role"]
        await stack.db.put(tenant, "member", m)
        await changed(tenant, None, "members")
        return public_member(m)

    @app.delete("/api/members/{mid}")
    async def remove_member(request: Request, mid: str):
        tenant = T(request)
        m = await get_or_404(tenant, "member", mid, Member)
        if m.role == "owner" and M(request)["role"] != "owner":
            raise HTTPException(403, "only an owner can remove owners")
        await stack.db.delete(tenant, "member", mid)
        await stack.db.kv_set(f"member:{m.hash}", None)
        await changed(tenant, None, "members")
        return {"ok": True}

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

    # ───────────────────────────────────────────── projects
    class ProjectIn(BaseModel):
        name: str = ""
        path: str
        description: str = ""
        instructions: str = ""
        create: bool = True

    async def project_counts(tenant: str, p: Project) -> dict:
        tasks = await stack.db.list(tenant, "task", Task, project=p.id)
        goals = await stack.db.list(tenant, "goal", Goal, project=p.id)
        ideas = await stack.db.list(tenant, "idea", Idea, project=p.id)
        return {"tasks": sum(t.status in ("pending", "active", "evaluating", "troubleshooting") for t in tasks),
                "goals": sum(g.status == "active" for g in goals), "ideas": sum(i.status == "new" for i in ideas)}

    @app.get("/api/projects")
    async def projects(request: Request):
        tenant = T(request)
        out = []
        for p in await stack.db.list(tenant, "project", Project):
            out.append({**p.model_dump(), "exists": Path(p.path).is_dir(), "counts": await project_counts(tenant, p)})
        return out

    @app.post("/api/projects")
    async def create_project(request: Request, body: ProjectIn):
        tenant = T(request)
        path = Path(os.path.expanduser(body.path)).resolve()
        if not path.is_dir():
            if not body.create:
                raise HTTPException(400, "folder does not exist")
            path.mkdir(parents=True, exist_ok=True)
        if any(Path(p.path) == path for p in await stack.db.list(tenant, "project", Project)):
            raise HTTPException(409, "a project already uses this folder")
        p = Project(name=body.name.strip() or path.name, path=str(path), description=body.description,
                    instructions=body.instructions)
        await stack.db.put(tenant, "project", p)
        await changed(tenant, None, "projects")
        return p

    @app.patch("/api/projects/{pid}")
    async def edit_project(request: Request, pid: str, body: dict = Body(...)):
        tenant = T(request)
        p = await P(tenant, pid)
        for k in ("name", "description", "instructions", "archived", "color"):
            if k in body:
                setattr(p, k, body[k])
        await stack.db.put(tenant, "project", p)
        await changed(tenant, None, "projects")
        return p

    @app.delete("/api/projects/{pid}")
    async def delete_project(request: Request, pid: str):
        tenant = T(request)
        p = await P(tenant, pid)
        if p.default:
            raise HTTPException(400, "the default project cannot be deleted; archive it instead")
        await stack.db.delete_project(tenant, pid)
        await stack.db.delete(tenant, "project", pid)
        await changed(tenant, None, "projects")
        return {"ok": True, "note": "project records deleted; the folder on disk was left untouched"}

    @app.get("/api/fs/browse")
    async def browse(path: str = "~"):
        p = Path(os.path.expanduser(path)).resolve()
        if not p.is_dir():
            raise HTTPException(400, "not a folder")
        dirs = sorted(x.name for x in p.iterdir() if x.is_dir() and not x.name.startswith("."))[:500]
        return {"path": str(p), "parent": str(p.parent) if p != p.parent else None, "dirs": dirs}

    # ───────────────────────────────────────────── agents
    @app.get("/api/agents")
    async def agents(request: Request):
        return await stack.agents(T(request))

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

    # ───────────────────────────────────────────── sessions (chat)
    @app.get("/api/sessions")
    async def sessions(request: Request, project: str, include_sub: bool = False):
        tenant = T(request)
        ss = [s for s in await stack.db.list(tenant, "session", Session, project=project) if include_sub or s.kind != "sub"]
        ss.sort(key=lambda s: -s.updated)
        return [{**s.model_dump(), "running": stack.runs.running(s.id)} for s in ss]

    @app.post("/api/sessions")
    async def new_session(request: Request, body: dict = Body(...)):
        tenant = T(request)
        await P(tenant, body["project"])
        s = Session(project=body["project"], agent=body.get("agent") or "lead", created_by=who(request))
        await stack.save_session(tenant, s)
        return s

    @app.get("/api/sessions/{sid}")
    async def get_session(request: Request, sid: str):
        tenant = T(request)
        s = await get_or_404(tenant, "session", sid, Session)
        subs = [x.id for x in await stack.db.list(tenant, "session", Session, project=s.project) if x.parent == sid]
        return {"session": s, "messages": await stack.db.messages(tenant, sid), "running": stack.runs.running(sid),
                "subs": subs}

    @app.patch("/api/sessions/{sid}")
    async def edit_session(request: Request, sid: str, body: dict = Body(...)):
        tenant = T(request)
        s = await get_or_404(tenant, "session", sid, Session)
        if "title" in body:
            s.title = str(body["title"])[:120]
        if "agent" in body:
            s.agent = str(body["agent"])
        await stack.save_session(tenant, s)
        await changed(tenant, s.project, "sessions")
        return s

    @app.delete("/api/sessions/{sid}")
    async def delete_session(request: Request, sid: str):
        tenant = T(request)
        s = await get_or_404(tenant, "session", sid, Session)
        await stack.runs.stop(sid)
        for x in await stack.db.list(tenant, "session", Session, project=s.project):
            if x.parent == sid:
                await stack.db.delete_messages(tenant, x.id)
                await stack.db.delete(tenant, "session", x.id)
        await stack.db.delete_messages(tenant, sid)
        await stack.db.delete(tenant, "session", sid)
        await changed(tenant, s.project, "sessions")
        return {"ok": True}

    @app.post("/api/sessions/{sid}/messages")
    async def send(request: Request, sid: str, body: dict = Body(...)):
        tenant = T(request)
        s = await get_or_404(tenant, "session", sid, Session)
        text = str(body.get("text", "")).strip()
        images = [str(x) for x in (body.get("images") or [])][:10]
        if not text and not images:
            raise HTTPException(400, "empty message")
        if images:
            p = await P(tenant, s.project)
            for rel in images:
                f = _safe(p, rel)
                if not f.is_file() or not vision.is_image(f):
                    raise HTTPException(400, f"not an image: {rel}")
        try:
            return await stack.runs.chat(tenant, s, text, images, actor(request))
        except PermissionError as e:
            raise HTTPException(403, str(e))

    @app.post("/api/sessions/{sid}/stop")
    async def stop(request: Request, sid: str):
        return {"stopped": await stack.runs.stop(sid)}

    @app.post("/api/sessions/{sid}/attach")
    async def attach(request: Request, sid: str, file: UploadFile = File(...)):
        tenant = T(request)
        s = await get_or_404(tenant, "session", sid, Session)
        p = await P(tenant, s.project)
        d = Path(p.path) / ".stage1" / "attachments"
        d.mkdir(parents=True, exist_ok=True)
        name = Path(file.filename or "file").name
        dest = d / f"{int(time.time())}-{name}"
        dest.write_bytes(await file.read())
        rel = str(dest.relative_to(p.path))
        if vision.is_image(dest):
            # images go to the model as images; no OCR preview pasted into the message
            w, h = vision.dimensions(dest)
            return {"path": rel, "name": name, "preview": "", "image": True, "width": w, "height": h}
        text = await asyncio.to_thread(documents.extract, dest)
        return {"path": rel, "name": name, "preview": text[:20000], "image": False}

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

    # ───────────────────────────────────────────── memory
    @app.get("/api/memory")
    async def memory(request: Request, project: str | None = None, q: str = "", kind: str | None = None):
        tenant = T(request)
        if q.strip():
            hits = await stack.memory.search(tenant, project, q, k=50, kinds=[kind] if kind else None)
            return [{**m.model_dump(exclude={"embedding"}), "score": s, "indexed": m.embedding is not None} for m, s in hits]
        items = await stack.memory.all(tenant, project)
        items = [m for m in items if not kind or m.kind == kind]
        return [{**m.model_dump(exclude={"embedding"}), "indexed": m.embedding is not None}
                for m in sorted(items, key=lambda m: -m.created)[:500]]

    @app.post("/api/memory")
    async def add_memory(request: Request, body: dict = Body(...)):
        m = await stack.memory.add(T(request), body.get("project", ""), body["text"], body.get("kind", "fact"), by="user")
        return m.model_dump(exclude={"embedding"})

    @app.delete("/api/memory/{mid}")
    async def forget(request: Request, mid: str):
        await stack.db.delete(T(request), "memory", mid)
        return {"ok": True}

    @app.post("/api/memory/reindex")
    async def reindex(request: Request):
        return {"indexed": await stack.memory.reindex(T(request))}

    # ───────────────────────────────────────────── canvas
    @app.get("/api/canvas")
    async def canvas(request: Request, project: str):
        docs = await stack.db.list(T(request), "canvas", CanvasDoc, project=project)
        return [d.model_dump(exclude={"versions", "content"}) | {"size": len(d.content), "versions": len(d.versions)}
                for d in sorted(docs, key=lambda d: -d.updated)]

    @app.get("/api/canvas/{cid}")
    async def canvas_doc(request: Request, cid: str):
        return await get_or_404(T(request), "canvas", cid, CanvasDoc)

    @app.post("/api/canvas")
    async def canvas_create(request: Request, body: dict = Body(...)):
        tenant = T(request)
        d = CanvasDoc(project=body["project"], title=body.get("title") or "Untitled", kind=body.get("kind", "markdown"),
                      content=body.get("content", ""), by=M(request)["name"])
        await stack.db.put(tenant, "canvas", d, project=d.project)
        await changed(tenant, d.project, "canvas")
        return d

    @app.patch("/api/canvas/{cid}")
    async def canvas_edit(request: Request, cid: str, body: dict = Body(...)):
        tenant = T(request)
        d = await get_or_404(tenant, "canvas", cid, CanvasDoc)
        if "content" in body and body["content"] != d.content:
            d.versions = (d.versions + [CanvasVersion(by=d.by, content=d.content, ts=d.updated)])[-30:]
            d.content, d.by = body["content"], M(request)["name"]
        if "title" in body:
            d.title = body["title"]
        if "kind" in body:
            d.kind = body["kind"]
        d.updated = now()
        await stack.db.put(tenant, "canvas", d, project=d.project)
        await stack.emit(tenant, d.project, "canvas", {"id": d.id, "title": d.title, "by": M(request)["name"]}, agent="user")
        return d

    @app.delete("/api/canvas/{cid}")
    async def canvas_delete(request: Request, cid: str):
        tenant = T(request)
        d = await get_or_404(tenant, "canvas", cid, CanvasDoc)
        await stack.db.delete(tenant, "canvas", cid)
        await changed(tenant, d.project, "canvas")
        return {"ok": True}

    @app.post("/api/canvas/{cid}/save")
    async def canvas_save(request: Request, cid: str, body: dict = Body(...)):
        tenant = T(request)
        d = await get_or_404(tenant, "canvas", cid, CanvasDoc)
        p = await P(tenant, d.project)
        dest = _safe(p, body["path"])
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(d.content)
        return {"ok": True, "path": str(dest.relative_to(Path(p.path).resolve()))}

    # ───────────────────────────────────────────── files
    def _safe(p: Project, rel: str) -> Path:
        root = Path(p.path).resolve()
        target = (root / (rel or ".")).resolve()
        if target != root and not str(target).startswith(str(root) + os.sep):
            raise HTTPException(403, "path outside project")
        return target

    @app.get("/api/files/tree")
    async def tree(request: Request, project: str, path: str = ""):
        p = await P(T(request), project)
        d = _safe(p, path)
        if not d.is_dir():
            raise HTTPException(404, "not a folder")
        root = Path(p.path).resolve()
        out = []
        for x in sorted(d.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if x.name in IGNORE_DIRS or x.name == ".git":
                continue
            try:
                st = x.stat()
            except OSError:
                continue
            out.append({"name": x.name, "path": str(x.relative_to(root)), "dir": x.is_dir(), "size": st.st_size,
                        "mtime": st.st_mtime})
        return out

    @app.get("/api/files/read")
    async def read(request: Request, project: str, path: str):
        p = await P(T(request), project)
        f = _safe(p, path)
        if not f.is_file():
            raise HTTPException(404, "not a file")
        st = f.stat()
        mime = mimetypes.guess_type(f.name)[0] or ""
        ext = f.suffix.lower()
        if ext in (".pdf", ".docx", ".pptx", ".xlsx", ".xlsm", ".ipynb"):
            return {"kind": "document", "text": await asyncio.to_thread(documents.extract, f), "size": st.st_size,
                    "mime": mime, "mtime": st.st_mtime}
        if mime.startswith(("image/", "audio/", "video/")):
            return {"kind": "media", "mime": mime, "size": st.st_size, "mtime": st.st_mtime}
        if st.st_size > 2_000_000 or not documents.is_text(f):
            return {"kind": "binary", "size": st.st_size, "mime": mime, "mtime": st.st_mtime}
        return {"kind": "text", "text": f.read_text(errors="replace"), "size": st.st_size, "mime": mime, "mtime": st.st_mtime}

    @app.get("/api/files/raw")
    async def raw(request: Request, project: str, path: str):
        p = await P(T(request), project)
        f = _safe(p, path)
        if not f.is_file():
            raise HTTPException(404, "not a file")
        # sandbox: an HTML file an agent wrote must not be able to call this API with the user's session
        return FileResponse(f, headers={"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"})

    @app.put("/api/files/write")
    async def write(request: Request, body: dict = Body(...)):
        tenant = T(request)
        p = await P(tenant, body["project"])
        f = _safe(p, body["path"])
        if body.get("expect_mtime") and f.exists() and abs(f.stat().st_mtime - float(body["expect_mtime"])) > 0.001:
            raise HTTPException(409, "the file changed on disk since you opened it")
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(body.get("content", ""))
        await stack.emit(tenant, p.id, "file.changed", {"path": body["path"], "agent": "user"})
        return {"ok": True, "mtime": f.stat().st_mtime}

    @app.post("/api/files/mkdir")
    async def mkdir(request: Request, body: dict = Body(...)):
        p = await P(T(request), body["project"])
        _safe(p, body["path"]).mkdir(parents=True, exist_ok=True)
        return {"ok": True}

    @app.delete("/api/files")
    async def rm(request: Request, project: str, path: str):
        tenant = T(request)
        p = await P(tenant, project)
        f = _safe(p, path)
        if f == Path(p.path).resolve():
            raise HTTPException(400, "refusing to delete the project root")
        if f.is_dir():
            shutil.rmtree(f)
        elif f.exists():
            f.unlink()
        await stack.emit(tenant, p.id, "file.changed", {"path": path, "agent": "user"})
        return {"ok": True}

    @app.post("/api/files/upload")
    async def upload(request: Request, project: str = Form(...), path: str = Form(""), file: UploadFile = File(...)):
        tenant = T(request)
        p = await P(tenant, project)
        d = _safe(p, path)
        d.mkdir(parents=True, exist_ok=True)
        dest = _safe(p, str((d / Path(file.filename or "upload").name).relative_to(Path(p.path).resolve())))
        dest.write_bytes(await file.read())
        await stack.emit(tenant, p.id, "file.changed", {"path": str(dest), "agent": "user"})
        return {"ok": True}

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

    @app.get("/api/keys")
    async def keys(request: Request):
        return [k.model_dump(exclude={"hash"}) for k in await stack.db.list(T(request), "apikey", ApiKey)]

    @app.post("/api/keys")
    async def new_key(request: Request, body: dict = Body(...)):
        raw = await create_api_key(stack, T(request), str(body.get("name", "key"))[:60])
        return {"key": raw, "note": "store it now: it is not shown again"}

    @app.delete("/api/keys/{kid}")
    async def del_key(request: Request, kid: str):
        tenant = T(request)
        k = await get_or_404(tenant, "apikey", kid, ApiKey)
        await stack.db.delete(tenant, "apikey", kid)
        await stack.db.kv_set(f"apikey:{k.hash}", None)
        return {"ok": True}

    # ───────────────────────────────────────────── websocket
    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        host = (socket.headers.get("host") or "").rsplit(":", 1)[0]
        if open_mode():
            origin = socket.headers.get("origin")
            if host not in LOOPBACK_HOSTS or (origin and urlparse(origin).hostname not in LOOPBACK_HOSTS):
                await socket.close(code=4403)
                return
            tenant, member = await resolve(socket.query_params.get("token")) or (DEFAULT_TENANT, LOCAL_OWNER)
        else:
            r = await resolve(socket.query_params.get("token"))
            if not r:
                await socket.close(code=4401)
                return
            tenant, member = r
        await socket.accept()
        conn = secrets.token_hex(8)
        WS_CLIENTS.inc()
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=5000)

        def on_event(ev: dict) -> None:
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass  # a stalled client loses deltas, not the server

        unsub = stack.bus.subscribe(tenant, on_event)

        async def pump() -> None:
            while True:
                ev = await queue.get()
                await socket.send_text(json.dumps(ev, default=str))

        sender = asyncio.create_task(pump())
        try:
            await stack.presence_join(tenant, conn, member)
            await socket.send_text(json.dumps({"type": "hello", "data": {
                "tenant": tenant, "live": stack.runs.live(tenant), "me": member, "online": stack.online(tenant)}}))
            while True:
                msg = await socket.receive_text()
                if msg == "ping":
                    await socket.send_text(json.dumps({"type": "pong"}))
                    continue
                try:
                    m = json.loads(msg)
                except ValueError:
                    continue
                if isinstance(m, dict) and m.get("type") == "view":  # what this human is looking at
                    await stack.presence_view(tenant, conn, str(m.get("project") or ""), str(m.get("session") or ""))
        except WebSocketDisconnect:
            pass
        finally:
            await stack.presence_leave(tenant, conn)
            unsub()
            sender.cancel()
            WS_CLIENTS.dec()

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
