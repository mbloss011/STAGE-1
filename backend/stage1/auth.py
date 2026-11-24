"""Tokens, roles and permission helpers shared by the HTTP layer and the CLI."""


from __future__ import annotations

import hashlib
import os
import secrets
import time
from pathlib import Path

from fastapi import HTTPException

from .core import Stack
from .models import (
    ApiKey,
    Member,
    Project,
)

STATIC = Path(__file__).parent.parent / "web" / "static"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "[::1]"}


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


MEMBER_COLORS = ["#38bdf8", "#f97316", "#a3e635", "#e879f9", "#facc15", "#2dd4bf", "#fb7185", "#818cf8"]
ROLE_RANK = {"viewer": 0, "member": 1, "admin": 2, "owner": 3}
# writes to these need an admin; members run the work, admins configure the workspace
ADMIN_PATHS = ("/api/settings", "/api/keys", "/api/members", "/api/agents", "/api/mcp", "/api/hooks", "/api/skills",
               "/api/projects", "/api/memory/reindex", "/api/team", "/api/audit")
# security-relevant writes land in the audit log (GET /api/audit)
AUDITED = ("/api/settings", "/api/keys", "/api/members", "/api/me/token", "/api/agents", "/api/team", "/api/mcp",
           "/api/hooks", "/api/skills", "/api/projects", "/api/approvals", "/api/memory/reindex")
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


async def create_member(stack: Stack, tenant: str, name: str, role: str = "member", email: str = "",
                        expires_days: float | None = None) -> tuple[Member, str]:
    raw = "s1m_" + secrets.token_urlsafe(32)
    n = len(await stack.db.list(tenant, "member", Member))
    m = Member(name=name[:60] or "Member", email=email[:120], role=role if role in ROLE_RANK else "member",  # type: ignore[arg-type]
               color=MEMBER_COLORS[n % len(MEMBER_COLORS)], hash=hash_key(raw), prefix=raw[:10], expires=expiry(expires_days))
    await stack.db.put(tenant, "member", m)
    await stack.db.kv_set(f"member:{m.hash}", {"tenant": tenant, "id": m.id})
    return m, raw


def expiry(days: float | int | None) -> float:
    return time.time() + float(days) * 86400 if days and float(days) > 0 else 0.0


async def create_api_key(stack: Stack, tenant: str, name: str, expires_days: float | None = None) -> str:
    raw = "ask_" + secrets.token_urlsafe(32)
    k = ApiKey(name=name, tenant=tenant, hash=hash_key(raw), prefix=raw[:10], expires=expiry(expires_days))
    await stack.db.put(tenant, "apikey", k)
    await stack.db.kv_set(f"apikey:{k.hash}", {"tenant": tenant, "id": k.id})
    return raw




def _safe(p: Project, rel: str) -> Path:
    root = Path(p.path).resolve()
    target = (root / (rel or ".")).resolve()
    if target != root and not str(target).startswith(str(root) + os.sep):
        raise HTTPException(403, "path outside project")
    return target
