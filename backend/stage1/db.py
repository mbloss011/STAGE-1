"""Persistence.

A small document store over SQLAlchemy Core: works on SQLite (default) and PostgreSQL
(``DATABASE_URL=postgresql+asyncpg://...``). Every row is scoped to a tenant.

Tables
  records   typed JSON documents (projects, agents, goals, tasks, ideas, canvas, memory, ...)
  messages  chat transcripts, append-only, one row per message
  events    activity log (agent handoffs, task transitions, tool calls) for the Team timeline
  usage     token accounting per tenant / project / agent / provider / model
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Iterable
from typing import Any, TypeVar

from pydantic import BaseModel
from sqlalchemy import (
    JSON,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    and_,
    delete,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

metadata = MetaData()

records = Table(
    "records", metadata,
    Column("tenant", String(64), primary_key=True),
    Column("kind", String(32), primary_key=True),
    Column("id", String(64), primary_key=True),
    Column("project", String(64), nullable=True),
    Column("data", JSON, nullable=False),
    Column("created", Float, nullable=False),
    Column("updated", Float, nullable=False),
    Index("ix_records_scope", "tenant", "kind", "project"),
)

messages = Table(
    "messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False),
    Column("session", String(64), nullable=False),
    Column("data", JSON, nullable=False),
    Column("ts", Float, nullable=False),
    Index("ix_messages_session", "session", "id"),
)

events = Table(
    "events", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False),
    Column("project", String(64), nullable=True),
    Column("type", String(64), nullable=False),
    Column("agent", String(64), nullable=True),
    Column("data", JSON, nullable=False),
    Column("ts", Float, nullable=False),
    Index("ix_events_scope", "tenant", "project", "id"),
)

usage = Table(
    "usage", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("tenant", String(64), nullable=False),
    Column("project", String(64), nullable=True),
    Column("agent", String(64), nullable=True),
    Column("provider", String(64), nullable=False),
    Column("model", String(200), nullable=False),
    Column("prompt_tokens", Integer, nullable=False, default=0),
    Column("completion_tokens", Integer, nullable=False, default=0),
    Column("task", String(64), nullable=True),
    Column("ts", Float, nullable=False),
    Index("ix_usage_scope", "tenant", "ts"),
)

kv = Table(
    "kv", metadata,
    Column("key", String(200), primary_key=True),
    Column("value", Text, nullable=False),
)

from . import migrations  # noqa: E402

T = TypeVar("T", bound=BaseModel)


def new_id(prefix: str = "") -> str:
    return f"{prefix}{uuid.uuid4().hex[:12]}"


class Database:
    def __init__(self, url: str):
        kw: dict[str, Any] = {}
        if url.startswith("sqlite"):
            kw["connect_args"] = {"timeout": 30}
        else:
            kw.update(pool_size=10, max_overflow=20, pool_pre_ping=True)
        self.url = url
        self.engine: AsyncEngine = create_async_engine(url, **kw)

    async def init(self) -> None:
        async with self.engine.begin() as conn:
            if self.url.startswith("sqlite"):
                await conn.exec_driver_sql("PRAGMA journal_mode=WAL")
            await conn.run_sync(metadata.create_all)
            await conn.run_sync(migrations.migrate)

    async def close(self) -> None:
        await self.engine.dispose()

    # ───────────────────────────────────────────── records
    async def put(self, tenant: str, kind: str, obj: BaseModel, project: str | None = None) -> None:
        data = obj.model_dump(mode="json")
        oid = data["id"]
        now = time.time()
        async with self.engine.begin() as conn:
            res = await conn.execute(
                update(records).where(and_(records.c.id == oid, records.c.tenant == tenant, records.c.kind == kind))
                .values(data=data, project=project, updated=now)
            )
            if res.rowcount == 0:
                await conn.execute(insert(records).values(
                    id=oid, kind=kind, tenant=tenant, project=project, data=data, created=now, updated=now))

    async def get(self, tenant: str, kind: str, oid: str, model: type[T]) -> T | None:
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(records.c.data).where(and_(
                records.c.id == oid, records.c.tenant == tenant, records.c.kind == kind)))).first()
        return model.model_validate(row[0]) if row else None

    async def list(self, tenant: str, kind: str, model: type[T], project: str | None = None) -> list[T]:
        q = select(records.c.data).where(and_(records.c.tenant == tenant, records.c.kind == kind))
        if project is not None:
            q = q.where(records.c.project == project)
        q = q.order_by(records.c.created)
        async with self.engine.connect() as conn:
            rows = (await conn.execute(q)).all()
        out = []
        for (d,) in rows:
            try:
                out.append(model.model_validate(d))
            except Exception:  # noqa: BLE001 - a record from an older schema must not break listing
                continue
        return out

    async def delete(self, tenant: str, kind: str, oid: str) -> bool:
        async with self.engine.begin() as conn:
            res = await conn.execute(delete(records).where(and_(
                records.c.id == oid, records.c.tenant == tenant, records.c.kind == kind)))
        return res.rowcount > 0

    async def delete_project(self, tenant: str, project: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(delete(records).where(and_(records.c.tenant == tenant, records.c.project == project)))
            await conn.execute(delete(events).where(and_(events.c.tenant == tenant, events.c.project == project)))

    async def tenants(self) -> list[str]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(records.c.tenant).distinct())).all()
        return [r[0] for r in rows]

    # ───────────────────────────────────────────── messages
    async def add_message(self, tenant: str, session: str, msg: dict) -> int:
        async with self.engine.begin() as conn:
            res = await conn.execute(insert(messages).values(tenant=tenant, session=session, data=msg, ts=time.time()))
        return int(res.inserted_primary_key[0])

    async def messages(self, tenant: str, session: str) -> list[dict]:
        async with self.engine.connect() as conn:
            rows = (await conn.execute(select(messages.c.id, messages.c.data).where(and_(
                messages.c.tenant == tenant, messages.c.session == session)).order_by(messages.c.id))).all()
        return [{**d, "_id": i} for i, d in rows]

    async def replace_messages(self, tenant: str, session: str, msgs: Iterable[dict]) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(delete(messages).where(and_(messages.c.tenant == tenant, messages.c.session == session)))
            now = time.time()
            rows = [{"tenant": tenant, "session": session, "data": {k: v for k, v in m.items() if k != "_id"}, "ts": now}
                    for m in msgs]
            if rows:
                await conn.execute(insert(messages), rows)

    async def delete_messages(self, tenant: str, session: str) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(delete(messages).where(and_(messages.c.tenant == tenant, messages.c.session == session)))

    # ───────────────────────────────────────────── events
    async def add_event(self, tenant: str, project: str | None, type_: str, agent: str | None, data: dict) -> dict:
        ts = time.time()
        async with self.engine.begin() as conn:
            res = await conn.execute(insert(events).values(
                tenant=tenant, project=project, type=type_, agent=agent, data=data, ts=ts))
        return {"id": int(res.inserted_primary_key[0]), "project": project, "type": type_, "agent": agent, "data": data, "ts": ts}

    async def events(self, tenant: str, project: str | None, limit: int = 200, before: int | None = None,
                     type_: str | None = None) -> list[dict]:
        q = select(events).where(events.c.tenant == tenant)
        q = q.where(events.c.type == type_) if type_ else q.where(events.c.type != "audit")  # audit rows have their own endpoint
        if project:
            q = q.where(events.c.project == project)
        if before:
            q = q.where(events.c.id < before)
        q = q.order_by(events.c.id.desc()).limit(limit)
        async with self.engine.connect() as conn:
            rows = (await conn.execute(q)).mappings().all()
        return [{"id": r["id"], "project": r["project"], "type": r["type"], "agent": r["agent"], "data": r["data"], "ts": r["ts"]}
                for r in rows]

    # ───────────────────────────────────────────── usage
    async def add_usage(self, tenant: str, project: str | None, agent: str | None, provider: str, model: str,
                        prompt_tokens: int, completion_tokens: int, task: str | None = None) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(insert(usage).values(
                tenant=tenant, project=project, agent=agent, provider=provider, model=model,
                prompt_tokens=prompt_tokens, completion_tokens=completion_tokens, task=task, ts=time.time()))

    async def usage_summary(self, tenant: str, since: float, project: str | None = None) -> dict:
        base = and_(usage.c.tenant == tenant, usage.c.ts >= since)
        if project:
            base = and_(base, usage.c.project == project)
        tot = (func.sum(usage.c.prompt_tokens).label("prompt"), func.sum(usage.c.completion_tokens).label("completion"),
               func.count().label("calls"))
        out: dict[str, Any] = {}
        async with self.engine.connect() as conn:
            for key, col in (("by_agent", usage.c.agent), ("by_model", usage.c.model), ("by_provider", usage.c.provider), ("by_task", usage.c.task)):
                rows = (await conn.execute(select(col.label("k"), *tot).where(base).group_by(col))).mappings().all()
                out[key] = [{"key": r["k"] or "-", "prompt": int(r["prompt"] or 0), "completion": int(r["completion"] or 0),
                             "calls": int(r["calls"])} for r in rows]
            day = func.floor(usage.c.ts / 86400)
            rows = (await conn.execute(select(day.label("d"), *tot).where(base).group_by(day).order_by(day))).mappings().all()
            out["by_day"] = [{"day": int(r["d"]) * 86400, "prompt": int(r["prompt"] or 0),
                              "completion": int(r["completion"] or 0), "calls": int(r["calls"])} for r in rows]
            today = time.time() - 86400
            rows = (await conn.execute(select(*tot).where(and_(base, usage.c.ts >= today)))).mappings().first()
            out["last_24h"] = {"prompt": int(rows["prompt"] or 0), "completion": int(rows["completion"] or 0),
                               "calls": int(rows["calls"] or 0)} if rows else {"prompt": 0, "completion": 0, "calls": 0}
        return out

    # ───────────────────────────────────────────── kv (settings, counters)
    async def kv_get(self, key: str, default: Any = None) -> Any:
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(kv.c.value).where(kv.c.key == key))).first()
        return json.loads(row[0]) if row else default

    async def kv_set(self, key: str, value: Any) -> None:
        raw = json.dumps(value)
        async with self.engine.begin() as conn:
            res = await conn.execute(update(kv).where(kv.c.key == key).values(value=raw))
            if res.rowcount == 0:
                await conn.execute(insert(kv).values(key=key, value=raw))
