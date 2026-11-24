"""knowledge routes."""


from __future__ import annotations

import asyncio
import mimetypes
import shutil
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

from .. import documents
from ..auth import _safe
from ..config import BootConfig
from ..core import Stack
from ..models import (
    CanvasDoc,
    CanvasVersion,
    now,
)
from ..tools import IGNORE_DIRS


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, P, M, get_or_404, changed = h.T, h.P, h.M, h.get_or_404, h.changed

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
