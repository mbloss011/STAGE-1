"""The service container shared by the API, the orchestrator and the agents."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from pathlib import Path
from typing import Any

from .bus import make_bus
from .config import BootConfig, Settings, deep_merge, default_settings
from .db import Database
from .llm import LLMHub
from .models import AgentProfile, Project, Session
from .team import default_team

log = logging.getLogger("stage1.core")

DEFAULT_TENANT = "default"


class Stack:
    def __init__(self, boot: BootConfig):
        self.boot = boot
        self.db = Database(boot.database_url)
        self.bus = make_bus(boot.bus, boot.nats_url, boot.nats_token)
        self.llm = LLMHub()
        self._settings: dict[str, Settings] = {}
        self._seeded: set[str] = set()
        self._lock = asyncio.Lock()
        self.started = time.time()
        # late-bound services (avoid import cycles)
        from .hooks import Hooks
        from .mcp_host import McpHost
        from .memory import MemoryService
        from .runs import RunManager
        from .skills import Skills
        self.memory = MemoryService(self)
        self.skills = Skills(boot.home / "skills")
        self.hooks = Hooks(self)
        self.mcp = McpHost(self)
        self.runs = RunManager(self)
        self.orchestrator: Any = None
        from .approvals import Approvals
        self.approvals = Approvals(self)
        # who is connected: tenant -> connection id -> {member, name, color, project, session, since}
        self.presence: dict[str, dict[str, dict]] = {}

    async def start(self) -> None:
        await self.db.init()
        await self.bus.start()
        await self.ensure_tenant(DEFAULT_TENANT)
        for t in await self.db.tenants():
            await self.ensure_tenant(t)
        asyncio.create_task(self.mcp.start_all())
        if self.boot.daemon:
            from .orchestrator import Orchestrator
            self.orchestrator = Orchestrator(self)
            await self.orchestrator.start()

    async def stop(self) -> None:
        if self.orchestrator:
            await self.orchestrator.stop()
        await self.runs.stop_all()
        await self.mcp.stop_all()
        await self.bus.stop()
        await self.llm.close()
        await self.db.close()

    # ───────────────────────────────────────────── settings
    async def settings(self, tenant: str) -> Settings:
        s = self._settings.get(tenant)
        if s is None:
            stored = await self.db.kv_get(f"settings:{tenant}", {})
            base = default_settings().model_dump()
            merged = deep_merge(base, stored)
            # providers are a list: stored list wins entirely, but newly-known defaults are appended
            if stored.get("providers"):
                known = {p["id"] for p in stored["providers"]}
                merged["providers"] = stored["providers"] + [p for p in base["providers"] if p["id"] not in known]
            s = Settings.model_validate(merged)
            self._settings[tenant] = s
        return s

    async def patch_settings(self, tenant: str, patch: dict) -> Settings:
        cur = (await self.settings(tenant)).model_dump()
        new = Settings.model_validate(deep_merge(cur, patch))
        await self.db.kv_set(f"settings:{tenant}", new.model_dump())
        self._settings[tenant] = new
        await self.emit(tenant, None, "changed", {"what": "settings"})
        return new

    # ───────────────────────────────────────────── events
    async def emit(self, tenant: str, project: str | None, type_: str, data: dict, agent: str | None = None,
                   persist: bool = False) -> None:
        if persist:
            ev = await self.db.add_event(tenant, project, type_, agent, data)
        else:
            ev = {"id": None, "project": project, "type": type_, "agent": agent, "data": data, "ts": time.time()}
        ev["tenant"] = tenant
        await self.bus.publish(ev)

    # ───────────────────────────────────────────── tenants & seed data
    async def ensure_tenant(self, tenant: str) -> None:
        if tenant in self._seeded:
            return
        async with self._lock:
            if tenant in self._seeded:
                return
            agents = await self.db.list(tenant, "agent", AgentProfile)
            have = {a.id for a in agents}
            defaults = {a.id: a for a in default_team()}
            for a in defaults.values():
                if a.id not in have:
                    await self.db.put(tenant, "agent", a)
            for a in agents:  # bring built-ins from earlier versions onto the STAGE-1 roles
                if not a.builtin or a.id not in defaults:
                    continue
                d, dirty = defaults[a.id], False
                if a.id == "researcher" and a.role == "specialist":
                    a.role, a.description, dirty = "researcher", d.description, True
                if "!delegate" in a.tools and "!delegate" not in d.tools:
                    a.tools, dirty = [x for x in a.tools if x != "!delegate"], True
                if a.id == "planner" and "delegate" not in a.tools and "*" not in a.tools:
                    a.tools, dirty = a.tools + ["delegate"], True
                if dirty:
                    await self.db.put(tenant, "agent", a)
            projects = await self.db.list(tenant, "project", Project)
            if not projects:
                path = Path(os.environ.get("STAGE1_DEFAULT_PROJECT", str(self.boot.home / "workspaces" / tenant))).expanduser()
                path.mkdir(parents=True, exist_ok=True)
                await self.db.put(tenant, "project", Project(name=path.name or "Workspace", path=str(path), default=True))
            self._seeded.add(tenant)

    # ───────────────────────────────────────────── presence (humans on the workspace)
    async def presence_join(self, tenant: str, conn: str, member: dict) -> None:
        self.presence.setdefault(tenant, {})[conn] = {
            "member": member.get("id", ""), "name": member.get("name", ""), "color": member.get("color", ""),
            "role": member.get("role", ""), "project": "", "session": "", "since": time.time()}
        await self._presence_changed(tenant)

    async def presence_view(self, tenant: str, conn: str, project: str = "", session: str = "") -> None:
        p = self.presence.get(tenant, {}).get(conn)
        if p and (p["project"], p["session"]) != (project, session):
            p["project"], p["session"] = project[:64], session[:64]
            await self._presence_changed(tenant)

    async def presence_leave(self, tenant: str, conn: str) -> None:
        if self.presence.get(tenant, {}).pop(conn, None):
            await self._presence_changed(tenant)

    def online(self, tenant: str) -> list[dict]:
        """One entry per member (a member with two tabs open is listed once, at their latest view)."""
        out: dict[str, dict] = {}
        for p in sorted(self.presence.get(tenant, {}).values(), key=lambda p: p["since"]):
            out[p["member"]] = p
        return list(out.values())

    async def _presence_changed(self, tenant: str) -> None:
        await self.emit(tenant, None, "presence", {"online": self.online(tenant)})

    # ───────────────────────────────────────────── lookups
    async def project(self, tenant: str, pid: str) -> Project:
        p = await self.db.get(tenant, "project", pid, Project)
        if not p:
            raise KeyError(f"project {pid} not found")
        return p

    async def agents(self, tenant: str) -> list[AgentProfile]:
        return await self.db.list(tenant, "agent", AgentProfile)

    async def agent(self, tenant: str, ref: str) -> AgentProfile | None:
        """By id, or by name (case-insensitive)."""
        a = await self.db.get(tenant, "agent", ref, AgentProfile)
        if a:
            return a
        ref_l = ref.strip().lstrip("@").lower()
        return next((x for x in await self.agents(tenant) if x.name.lower() == ref_l or x.id == ref_l), None)

    async def agent_by_role(self, tenant: str, role: str) -> AgentProfile | None:
        return next((a for a in await self.agents(tenant) if a.role == role and a.enabled), None)

    async def session(self, tenant: str, sid: str) -> Session | None:
        return await self.db.get(tenant, "session", sid, Session)

    async def touch_session(self, tenant: str, sid: str, **fields: Any) -> Session | None:
        """Update selected fields on the stored session (never overwrite concurrent edits such as a new title)."""
        s = await self.session(tenant, sid)
        if s:
            for k, v in fields.items():
                setattr(s, k, v)
            await self.save_session(tenant, s)
        return s

    async def save_session(self, tenant: str, s: Session) -> None:
        s.updated = time.time()
        await self.db.put(tenant, "session", s, project=s.project)
