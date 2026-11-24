"""MCP host: connects to configured MCP servers (stdio or streamable HTTP) and exposes their tools to
agents as ``mcp__<server>__<tool>``. Servers can be added and removed at runtime."""

from __future__ import annotations

import asyncio
import logging
import re
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .models import McpServer

if TYPE_CHECKING:
    from .core import Stack

log = logging.getLogger("aistack.mcp")


def slug(s: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", s)[:40]


@dataclass
class Conn:
    server: McpServer
    status: str = "starting"  # starting | ready | error | stopped
    error: str = ""
    tools: list[dict] = field(default_factory=list)
    session: Any = None
    task: asyncio.Task | None = None
    stop: asyncio.Event = field(default_factory=asyncio.Event)
    ready: asyncio.Event = field(default_factory=asyncio.Event)


class McpHost:
    def __init__(self, stack: "Stack"):
        self.stack = stack
        self.conns: dict[tuple[str, str], Conn] = {}

    @staticmethod
    def available() -> bool:
        try:
            import mcp  # noqa: F401
            return True
        except ImportError:
            return False

    async def start_all(self) -> None:
        if not self.available():
            return
        for tenant in await self.stack.db.tenants():
            for s in await self.stack.db.list(tenant, "mcp", McpServer):
                if s.enabled:
                    await self.start(tenant, s)

    async def start(self, tenant: str, server: McpServer) -> Conn:
        await self.stop(tenant, server.id)
        conn = Conn(server)
        self.conns[(tenant, server.id)] = conn
        conn.task = asyncio.create_task(self._run(tenant, conn))
        try:
            await asyncio.wait_for(conn.ready.wait(), 30)
        except asyncio.TimeoutError:
            conn.status, conn.error = "error", "timed out connecting"
        return conn

    async def _run(self, tenant: str, conn: Conn) -> None:
        from mcp import ClientSession, StdioServerParameters
        s = conn.server
        try:
            async with AsyncExitStack() as stack:
                if s.transport == "stdio":
                    from mcp.client.stdio import stdio_client
                    params = StdioServerParameters(command=s.command, args=s.args, env={**_base_env(), **s.env} or None)
                    read, write = await stack.enter_async_context(stdio_client(params))
                else:
                    from mcp.client.streamable_http import streamablehttp_client
                    read, write, _ = await stack.enter_async_context(streamablehttp_client(s.url, headers=s.headers or None))
                session = await stack.enter_async_context(ClientSession(read, write))
                await session.initialize()
                listed = await session.list_tools()
                conn.tools = [{"name": t.name, "description": t.description or "", "schema": t.inputSchema or {"type": "object"}}
                              for t in listed.tools]
                conn.session = session
                conn.status = "ready"
                conn.ready.set()
                await self.stack.emit(tenant, None, "changed", {"what": "mcp"})
                await conn.stop.wait()
        except Exception as e:  # noqa: BLE001
            conn.status, conn.error = "error", str(e)[:300] or e.__class__.__name__
            log.warning("MCP server %s failed: %s", s.name, conn.error)
        finally:
            conn.session = None
            if conn.status == "ready":
                conn.status = "stopped"
            conn.ready.set()

    async def stop(self, tenant: str, sid: str) -> None:
        conn = self.conns.pop((tenant, sid), None)
        if conn and conn.task:
            conn.stop.set()
            try:
                await asyncio.wait_for(conn.task, 5)
            except (asyncio.TimeoutError, Exception):  # noqa: BLE001
                conn.task.cancel()

    async def stop_all(self) -> None:
        for tenant, sid in list(self.conns):
            await self.stop(tenant, sid)

    def status(self, tenant: str) -> dict[str, dict]:
        return {sid: {"status": c.status, "error": c.error, "tools": [t["name"] for t in c.tools]}
                for (t, sid), c in self.conns.items() if t == tenant}

    def tools(self, tenant: str) -> list[tuple[str, dict, Conn]]:
        out = []
        for (t, _), c in self.conns.items():
            if t == tenant and c.status == "ready":
                for tool in c.tools:
                    out.append((f"mcp__{slug(c.server.name)}__{slug(tool['name'])}", tool, c))
        return out

    async def call(self, conn: Conn, tool: str, args: dict) -> str:
        if not conn.session:
            return "ERROR: MCP server is not connected"
        res = await asyncio.wait_for(conn.session.call_tool(tool, args), 300)
        parts = []
        for c in res.content:
            if getattr(c, "type", "") == "text":
                parts.append(c.text)
            else:
                parts.append(f"[{getattr(c, 'type', 'content')}]")
        text = "\n".join(parts) or "(no output)"
        return f"ERROR: {text}" if res.isError else text


def _base_env() -> dict[str, str]:
    import os
    return {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "USER", "LANG", "TERM", "SHELL")}
