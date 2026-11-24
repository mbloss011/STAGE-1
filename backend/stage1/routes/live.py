"""live routes."""


from __future__ import annotations

import asyncio
import json
import secrets
from urllib.parse import urlparse

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from ..auth import LOCAL_OWNER, LOOPBACK_HOSTS
from ..config import BootConfig
from ..core import DEFAULT_TENANT, Stack
from ..observability import WS_CLIENTS


def register(app: FastAPI, stack: Stack, boot: BootConfig, h) -> None:
    open_mode, resolve = h.open_mode, h.resolve

    # ───────────────────────────────────────────── websocket
    @app.websocket("/ws")
    async def ws(socket: WebSocket):
        host = (socket.headers.get("host") or "").rsplit(":", 1)[0]
        if open_mode():
            origin = socket.headers.get("origin")
            if host not in LOOPBACK_HOSTS or (origin and urlparse(origin).hostname not in LOOPBACK_HOSTS):
                await socket.close(code=4403)
                return
            tenant, member = await resolve(socket.query_params.get("token")) or (DEFAULT_TENANT, LOCAL_OWNER)
        else:
            r = await resolve(socket.query_params.get("token"))
            if not r:
                await socket.close(code=4401)
                return
            tenant, member = r
        await socket.accept()
        conn = secrets.token_hex(8)
        WS_CLIENTS.inc()
        queue: asyncio.Queue[dict] = asyncio.Queue(maxsize=5000)

        def on_event(ev: dict) -> None:
            try:
                queue.put_nowait(ev)
            except asyncio.QueueFull:
                pass  # a stalled client loses deltas, not the server

        unsub = stack.bus.subscribe(tenant, on_event)

        async def pump() -> None:
            while True:
                ev = await queue.get()
                await socket.send_text(json.dumps(ev, default=str))

        sender = asyncio.create_task(pump())
        try:
            await stack.presence_join(tenant, conn, member)
            await socket.send_text(json.dumps({"type": "hello", "data": {
                "tenant": tenant, "live": stack.runs.live(tenant), "me": member, "online": stack.online(tenant)}}))
            while True:
                msg = await socket.receive_text()
                if msg == "ping":
                    await socket.send_text(json.dumps({"type": "pong"}))
                    continue
                try:
                    m = json.loads(msg)
                except ValueError:
                    continue
                if isinstance(m, dict) and m.get("type") == "view":  # what this human is looking at
                    await stack.presence_view(tenant, conn, str(m.get("project") or ""), str(m.get("session") or ""))
        except WebSocketDisconnect:
            pass
        finally:
            await stack.presence_leave(tenant, conn)
            unsub()
            sender.cancel()
            WS_CLIENTS.dec()
