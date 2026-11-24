"""sessions routes."""


from __future__ import annotations

import asyncio
import time
from pathlib import Path

from fastapi import Body, FastAPI, File, HTTPException, Request, UploadFile

from .. import documents, vision
from ..auth import _safe
from ..config import BootConfig
from ..core import Stack
from ..models import (
    Session,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, P, who, actor, get_or_404, changed = h.T, h.P, h.who, h.actor, h.get_or_404, h.changed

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
