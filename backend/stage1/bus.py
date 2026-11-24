"""Event bus.

Everything the UI shows live (streamed tokens, tool calls, agent handoffs, task transitions) is an
event. ``LocalBus`` fans out in-process; ``NatsBus`` routes through NATS so several API replicas
behind a load balancer share one live stream (subject ``stage1.ev.<tenant>``).
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger("stage1.bus")

Handler = Callable[[dict], Awaitable[None] | None]


class LocalBus:
    name = "local"

    def __init__(self) -> None:
        self._subs: list[tuple[str | None, Handler]] = []

    async def start(self) -> None:
        return None

    async def stop(self) -> None:
        return None

    def subscribe(self, tenant: str | None, handler: Handler) -> Callable[[], None]:
        entry = (tenant, handler)
        self._subs.append(entry)

        def unsubscribe() -> None:
            if entry in self._subs:
                self._subs.remove(entry)

        return unsubscribe

    async def publish(self, event: dict) -> None:
        await self._deliver(event)

    async def _deliver(self, event: dict) -> None:
        tenant = event.get("tenant")
        for t, h in list(self._subs):
            if t is not None and t != tenant:
                continue
            try:
                r = h(event)
                if asyncio.iscoroutine(r):
                    await r
            except Exception:  # noqa: BLE001 - one bad subscriber must not stop the others
                log.exception("bus subscriber failed")

    @property
    def healthy(self) -> bool:
        return True


class NatsBus(LocalBus):
    name = "nats"

    def __init__(self, url: str, token: str | None = None) -> None:
        super().__init__()
        self.url = url
        self.token = token
        self._nc: Any = None

    async def start(self) -> None:
        import nats  # optional dependency

        async def on_msg(msg: Any) -> None:
            try:
                await self._deliver(json.loads(msg.data))
            except Exception:  # noqa: BLE001
                log.exception("bad bus message")

        opts: dict[str, Any] = {"servers": [self.url], "max_reconnect_attempts": -1, "reconnect_time_wait": 2,
                                "name": "stage1"}
        if self.token:
            opts["token"] = self.token
        self._nc = await nats.connect(**opts)
        await self._nc.subscribe("stage1.ev.>", cb=on_msg)
        log.info("event bus connected to %s", self.url)

    async def stop(self) -> None:
        if self._nc:
            await self._nc.drain()

    async def publish(self, event: dict) -> None:
        if not self._nc or not self._nc.is_connected:
            await self._deliver(event)  # degrade to local delivery rather than drop the event
            return
        await self._nc.publish(f"stage1.ev.{event.get('tenant', '_')}", json.dumps(event, default=str).encode())

    @property
    def healthy(self) -> bool:
        return bool(self._nc and self._nc.is_connected)


def make_bus(kind: str, url: str, token: str | None) -> LocalBus:
    if kind == "nats":
        return NatsBus(url, token)
    return LocalBus()
