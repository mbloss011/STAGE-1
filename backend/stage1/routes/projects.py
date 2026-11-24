"""projects routes."""


from __future__ import annotations

import os
from pathlib import Path

from fastapi import Body, FastAPI, HTTPException, Request
from pydantic import BaseModel

from ..config import BootConfig
from ..core import Stack
from ..models import (
    Goal,
    Idea,
    Project,
    Task,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, P, changed = h.T, h.P, h.changed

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
