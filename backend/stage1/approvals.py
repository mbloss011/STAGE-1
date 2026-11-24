"""Human approval gates for risky tool calls.

Rules are matched top to bottom against the tool name and its JSON arguments; the first match decides:
``allow`` (run), ``deny`` (refuse, the agent is told why) or ``ask`` (pause until a human approves or denies in
the UI, or the timeout passes and the call is denied). With no match the call runs.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from .core import Stack

DANGEROUS_BASH = (
    r"\brm\s+(-[a-zA-Z]*\s+)*-[a-zA-Z]*[rR][a-zA-Z]*\b|\bgit\s+push\b|\bgit\s+reset\s+--hard\b|\bgit\s+clean\s+-[a-z]*f"
    r"|\bsudo\b|\bmkfs\b|\bdd\s+if=|chmod\s+-R\s+7|(curl|wget)[^|;&]*\|\s*(sudo\s+)?(ba|z)?sh\b|\bDROP\s+(TABLE|DATABASE)\b"
    r"|>\s*/dev/sd|\bshutdown\b|\breboot\b|\bkill\s+-9\s+(-1|1)\b"
)


class Rule(BaseModel):
    tool: str = "*"  # tool name, or * for any
    match: str = ""  # regex searched in the JSON arguments; empty = always
    action: str = "ask"  # allow | ask | deny
    note: str = ""


class ApprovalSettings(BaseModel):
    enabled: bool = True
    timeout: int = 600  # seconds to wait for a human before the call is denied
    rules: list[Rule] = Field(default_factory=lambda: [
        Rule(tool="bash", match=DANGEROUS_BASH, action="ask", note="destructive, privileged or publishing shell command"),
    ])


class Decision(BaseModel):
    allowed: bool
    reason: str = ""


def evaluate(cfg: ApprovalSettings, tool: str, args: dict[str, Any]) -> Rule | None:
    if not cfg.enabled:
        return None
    blob = json.dumps(args, ensure_ascii=False)
    for r in cfg.rules:
        if r.tool not in ("*", tool):
            continue
        try:
            if r.match and not re.search(r.match, blob):
                continue
        except re.error:
            continue
        return r
    return None


class Approvals:
    def __init__(self, stack: Stack):
        self.stack = stack
        self.pending: dict[str, dict] = {}
        self._futures: dict[str, asyncio.Future[Decision]] = {}

    def list(self, tenant: str) -> list[dict]:
        return sorted((p for p in self.pending.values() if p["tenant"] == tenant), key=lambda p: p["ts"])

    async def gate(self, tenant: str, project: str, session: str, agent: str, tool: str, args: dict[str, Any]) -> Decision:
        cfg = (await self.stack.settings(tenant)).approvals
        rule = evaluate(cfg, tool, args)
        if rule is None or rule.action == "allow":
            return Decision(allowed=True)
        if rule.action == "deny":
            return Decision(allowed=False, reason=rule.note or "denied by an approval rule")
        aid = uuid.uuid4().hex[:10]
        item = {"id": aid, "tenant": tenant, "project": project, "session": session, "agent": agent, "tool": tool,
                "arguments": args, "note": rule.note, "ts": time.time(), "timeout": cfg.timeout}
        fut: asyncio.Future[Decision] = asyncio.get_running_loop().create_future()
        self.pending[aid], self._futures[aid] = item, fut
        await self.stack.emit(tenant, project, "approval.request", item, agent=agent, persist=True)
        try:
            d = await asyncio.wait_for(fut, cfg.timeout)
        except TimeoutError:
            d = Decision(allowed=False, reason=f"no human answered within {cfg.timeout}s")
        finally:
            self.pending.pop(aid, None)
            self._futures.pop(aid, None)
        await self.stack.emit(tenant, project, "approval.done", {"id": aid, "allowed": d.allowed, "reason": d.reason,
                                                                  "tool": tool}, agent=agent, persist=True)
        return d

    def resolve(self, tenant: str, aid: str, allowed: bool, by: str = "", reason: str = "") -> bool:
        p, fut = self.pending.get(aid), self._futures.get(aid)
        if not p or p["tenant"] != tenant or not fut or fut.done():
            return False
        fut.set_result(Decision(allowed=allowed, reason=reason or ("" if allowed else f"denied by {by or 'a human'}")))
        return True
