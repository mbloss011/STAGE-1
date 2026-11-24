"""Tracks every live agent run (chats, task runs, delegations) for steering, stopping and the Team view."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Any

from .agent import AgentRun
from .models import Session

if TYPE_CHECKING:
    from .core import Stack

MENTION = re.compile(r"^@([\w-]+)\s+", re.S)


class RunManager:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.active: dict[str, AgentRun] = {}  # session id -> run
        self.tasks: dict[str, asyncio.Task] = {}  # top-level session id -> asyncio task

    async def track(self, run: AgentRun, coro: Awaitable[str]) -> str:
        self.active[run.session.id] = run
        try:
            return await coro
        finally:
            if self.active.get(run.session.id) is run:
                del self.active[run.session.id]

    def running(self, sid: str) -> bool:
        return sid in self.active

    def live(self, tenant: str) -> list[dict]:
        out = []
        for sid, r in self.active.items():
            if r.tenant != tenant:
                continue
            out.append({"session": sid, "agent": r.agent.id, "project": r.project.id, "title": r.session.title,
                        "kind": r.session.kind, "tool": r.current_tool, "started": r.started, "depth": r.depth,
                        "parent": r.parent_session, "member": (r.member or {}).get("name", "")})
        return out

    async def chat(self, tenant: str, session: Session, text: str, images: list[str] | None = None,
                   member: dict | None = None) -> dict[str, Any]:
        """Send a user message: steer the run if one is in progress, otherwise start one.
        ``member`` is the human who sent it (shared workspaces); None for the local single-user mode."""
        images = images or []
        if session.id in self.active:
            if images:  # steering is text-only: point the agent at the files
                text = "\n".join(f"[image attached: {p} (use view_image or ocr to inspect it)]" for p in images) + "\n\n" + text
            await self.active[session.id].steer.put((text, member))
            await self.stack.emit(tenant, session.project, "run.steer_queued",
                                  {"session": session.id, "text": text, "by_name": (member or {}).get("name", "")})
            return {"steered": True}
        project = await self.stack.project(tenant, session.project)
        hook = await self.stack.hooks.run(tenant, "user_prompt", {"prompt": text, "session": session.id,
                                                                  "member": (member or {}).get("name", "")}, project.path)
        if hook.blocked:
            raise PermissionError(f"blocked by hook: {hook.reason}")
        agent_ref = session.agent or "lead"
        if m := MENTION.match(text):
            mentioned = await self.stack.agent(tenant, m.group(1))
            if mentioned and mentioned.enabled:
                agent_ref = mentioned.id
        agent = await self.stack.agent(tenant, agent_ref) or await self.stack.agent_by_role(tenant, "lead")
        if not agent:
            raise RuntimeError("no lead agent is configured")
        if session.title == "New chat":
            session.title = (text.strip().splitlines() or ["Image"])[0][:70] or "New chat"
            await self.stack.save_session(tenant, session)
            asyncio.create_task(self._name_session(tenant, session, text))
        prompt = text + (f"\n\n[hook context]\n{hook.context}" if hook.context else "")
        run = AgentRun(self.stack, tenant, project, session, agent)
        self.tasks[session.id] = asyncio.create_task(self._top(run, prompt, images, member))
        return {"started": True, "agent": agent.id}

    async def _top(self, run: AgentRun, prompt: str, images: list[str] | None = None, member: dict | None = None) -> None:
        try:
            await self.track(run, run.run(prompt, images=images, member=member))
            await self.stack.hooks.run(run.tenant, "stop", {"session": run.session.id}, run.project.path)
        except asyncio.CancelledError:
            pass
        finally:
            self.tasks.pop(run.session.id, None)

    async def _name_session(self, tenant: str, session: Session, text: str) -> None:
        try:
            res = await self.stack.llm.complete(await self.stack.settings(tenant), "@small", [
                {"role": "system", "content": "Give a 3-6 word title for a conversation that starts with the user message. "
                                              "Reply with the title only, no quotes."},
                {"role": "user", "content": text[:2000]}], max_tokens=30)
            title = res.text.strip().strip('"').splitlines()[0][:70] if res.text.strip() else ""
            if title:
                fresh = await self.stack.session(tenant, session.id)
                if fresh:
                    fresh.title = title
                    await self.stack.save_session(tenant, fresh)
                    await self.stack.emit(tenant, session.project, "changed", {"what": "sessions"})
        except Exception:  # noqa: BLE001 - naming is cosmetic
            pass

    async def stop(self, sid: str) -> bool:
        t = self.tasks.get(sid)
        if t:
            t.cancel()
            return True
        if self.stack.orchestrator and await self.stack.orchestrator.stop_session(sid):
            return True
        return False

    async def stop_all(self) -> None:
        for t in list(self.tasks.values()):
            t.cancel()
        if self.tasks:
            await asyncio.wait(list(self.tasks.values()), timeout=5)

    def started_at(self, sid: str) -> float:
        r = self.active.get(sid)
        return r.started if r else time.time()
