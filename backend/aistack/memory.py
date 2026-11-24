"""Long-term memory: facts, lessons, episodes. Hybrid retrieval (cosine + keyword + recency),
with a keyword-only fallback when the embedding model is down."""

from __future__ import annotations

import logging
import math
import re
import time
from typing import TYPE_CHECKING

from .models import Memory

if TYPE_CHECKING:
    from .core import Stack

log = logging.getLogger("aistack.memory")
_WORD = re.compile(r"[a-z0-9_]{3,}")


def _words(s: str) -> set[str]:
    return set(_WORD.findall(s.lower()))


def _cos(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class MemoryService:
    def __init__(self, stack: "Stack"):
        self.stack = stack

    async def _embed(self, tenant: str, texts: list[str]) -> list[list[float]] | None:
        try:
            return await self.stack.llm.embed(await self.stack.settings(tenant), texts)
        except Exception as e:  # noqa: BLE001
            log.debug("embedding unavailable: %s", e)
            return None

    async def add(self, tenant: str, project: str, text: str, kind: str = "fact", by: str = "",
                  tags: list[str] | None = None) -> Memory:
        text = text.strip()
        existing = await self.all(tenant, project)
        for m in existing:  # exact duplicates are not stored twice
            if m.text.strip().lower() == text.lower():
                return m
        m = Memory(project=project, kind=kind, text=text, by=by, tags=tags or [])  # type: ignore[arg-type]
        vec = await self._embed(tenant, [text])
        if vec:
            m.embedding = vec[0]
        await self.stack.db.put(tenant, "memory", m, project=project or None)
        await self.stack.emit(tenant, project, "changed", {"what": "memory"})
        return m

    async def all(self, tenant: str, project: str | None) -> list[Memory]:
        mine = await self.stack.db.list(tenant, "memory", Memory, project=project) if project else []
        shared = [m for m in await self.stack.db.list(tenant, "memory", Memory) if not m.project]
        return mine + shared if project else await self.stack.db.list(tenant, "memory", Memory)

    async def search(self, tenant: str, project: str | None, query: str, k: int = 8,
                     kinds: list[str] | None = None) -> list[tuple[Memory, float]]:
        items = [m for m in await self.all(tenant, project) if not kinds or m.kind in kinds]
        if not items:
            return []
        if not query.strip():
            return [(m, 0.0) for m in sorted(items, key=lambda m: -m.created)[:k]]
        settings = await self.stack.settings(tenant)
        qv = await self._embed(tenant, [query])
        qw = _words(query)
        now = time.time()
        scored = []
        for m in items:
            kw = len(qw & _words(m.text)) / max(1, len(qw))
            rec = math.exp(-(now - m.created) / (86400 * 60))
            if qv and m.embedding:
                sim = _cos(qv[0], m.embedding)
                if sim < settings.memory_min_similarity and kw == 0:
                    continue
                score = 0.7 * sim + 0.2 * kw + 0.1 * rec
            else:
                if kw == 0:
                    continue
                score = 0.85 * kw + 0.15 * rec
            scored.append((m, round(score, 4)))
        scored.sort(key=lambda x: -x[1])
        return scored[:k]

    async def reindex(self, tenant: str) -> int:
        n = 0
        for m in await self.stack.db.list(tenant, "memory", Memory):
            if m.embedding:
                continue
            vec = await self._embed(tenant, [m.text])
            if not vec:
                break
            m.embedding = vec[0]
            await self.stack.db.put(tenant, "memory", m, project=m.project or None)
            n += 1
        return n
