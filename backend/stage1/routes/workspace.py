"""workspace routes."""


from __future__ import annotations

import secrets

from fastapi import Body, FastAPI, HTTPException, Request

from ..auth import ROLE_RANK, create_member, hash_key, public_member
from ..config import BootConfig
from ..core import Stack
from ..models import (
    Member,
)


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    T, M, get_or_404, changed, open_mode = h.T, h.M, h.get_or_404, h.changed, h.open_mode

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
        m, raw = await create_member(stack, tenant, str(body.get("name", "")).strip(), role, str(body.get("email", "")),
                                    body.get("expires_days"))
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
