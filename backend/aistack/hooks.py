"""Shell hooks, same protocol as Claude Code: event JSON on stdin; exit 0 adds stdout as context;
exit 2 blocks the action with stderr as the reason."""

from __future__ import annotations

import asyncio
import fnmatch
import json
import logging
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from .models import Hook

if TYPE_CHECKING:
    from .core import Stack

log = logging.getLogger("aistack.hooks")


@dataclass
class HookResult:
    blocked: bool = False
    reason: str = ""
    context: str = ""


class Hooks:
    def __init__(self, stack: "Stack"):
        self.stack = stack

    async def run(self, tenant: str, event: str, payload: dict, cwd: str, matcher_value: str = "") -> HookResult:
        hooks = [h for h in await self.stack.db.list(tenant, "hook", Hook) if h.enabled and h.event == event]
        res = HookResult()
        for h in hooks:
            if matcher_value and not fnmatch.fnmatch(matcher_value, h.matcher or "*"):
                continue
            code, out, err = await self.exec(h, {"event": event, **payload}, cwd)
            if code == 2:
                return HookResult(True, err.strip() or "blocked by hook", res.context)
            if code == 0 and out.strip():
                res.context += out.strip() + "\n"
            elif code not in (0, 2):
                log.warning("hook %s exited %s: %s", h.command, code, err[:300])
        return res

    @staticmethod
    async def exec(h: Hook, payload: dict, cwd: str) -> tuple[int, str, str]:
        try:
            proc = await asyncio.create_subprocess_shell(
                h.command, cwd=cwd if os.path.isdir(cwd) else None, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                env={**os.environ, "AISTACK_HOOK_EVENT": payload.get("event", "")})
            out, err = await asyncio.wait_for(proc.communicate(json.dumps(payload, default=str).encode()), h.timeout)
            return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")
        except asyncio.TimeoutError:
            return 1, "", f"hook timed out after {h.timeout}s"
        except Exception as e:  # noqa: BLE001
            return 1, "", str(e)
