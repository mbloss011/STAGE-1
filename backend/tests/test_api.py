from __future__ import annotations

import asyncio

import httpx
import pytest

from aistack.api import create_api_key, create_app


@pytest.fixture
async def client(stack, boot):
    app = create_app(boot, stack)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:8770") as c:
        yield c


async def test_projects_sessions_and_chat(client, stack):
    projects = (await client.get("/api/projects")).json()
    pid = projects[0]["id"]
    s = (await client.post("/api/sessions", json={"project": pid})).json()
    stack.llm.script("Lead", "Hello there!")
    r = await client.post(f"/api/sessions/{s['id']}/messages", json={"text": "hi"})
    assert r.json()["started"]
    for _ in range(50):
        await asyncio.sleep(0.02)
        d = (await client.get(f"/api/sessions/{s['id']}")).json()
        if not d["running"] and len(d["messages"]) >= 2:
            break
    assert d["messages"][-1]["content"] == "Hello there!"
    assert d["messages"][-1]["agent"] == "lead"


async def test_mention_routes_to_agent(client, stack):
    pid = (await client.get("/api/projects")).json()[0]["id"]
    s = (await client.post("/api/sessions", json={"project": pid})).json()
    stack.llm.script("Researcher", "Found it.")
    r = await client.post(f"/api/sessions/{s['id']}/messages", json={"text": "@researcher find X"})
    assert r.json()["agent"] == "researcher"


async def test_task_crud_and_actions(client):
    pid = (await client.get("/api/projects")).json()[0]["id"]
    t = (await client.post("/api/tasks", json={"project": pid, "title": "T", "proposed": True})).json()
    assert t["status"] == "proposed"
    t = (await client.post(f"/api/tasks/{t['id']}/action", json={"action": "approve"})).json()
    assert t["status"] == "pending"
    r = await client.post(f"/api/tasks/{t['id']}/action", json={"action": "approve"})
    assert r.status_code == 400


async def test_agents_builtin_protection(client):
    r = await client.delete("/api/agents/lead")
    assert r.status_code == 400
    a = (await client.post("/api/agents", json={"name": "Designer", "role": "specialist"})).json()
    assert (await client.delete(f"/api/agents/{a['id']}")).json()["ok"]


async def test_cross_origin_and_bad_host_blocked(client):
    r = await client.get("/api/projects", headers={"origin": "https://evil.example"})
    assert r.status_code == 403
    r = await client.get("/api/projects", headers={"host": "evil.example"})
    assert r.status_code == 403


async def test_files_api_confined(client):
    pid = (await client.get("/api/projects")).json()[0]["id"]
    r = await client.put("/api/files/write", json={"project": pid, "path": "a/b.txt", "content": "x"})
    assert r.json()["ok"]
    assert (await client.get("/api/files/read", params={"project": pid, "path": "a/b.txt"})).json()["text"] == "x"
    r = await client.get("/api/files/read", params={"project": pid, "path": "../../etc/passwd"})
    assert r.status_code == 403
    raw = await client.get("/api/files/raw", params={"project": pid, "path": "a/b.txt"})
    assert raw.headers["content-security-policy"] == "sandbox"


async def test_settings_mask_secrets(client):
    await client.patch("/api/settings", json={"providers": [{"id": "x", "name": "X", "base_url": "http://x", "api_key": "sk-secret-1234"}]})
    s = (await client.get("/api/settings")).json()
    x = next(p for p in s["providers"] if p["id"] == "x")
    assert x["api_key"] == "••••1234" and x["has_key"]
    # sending the masked key back keeps the real one
    await client.patch("/api/settings", json={"providers": s["providers"]})
    s2 = (await client.get("/api/settings")).json()
    assert next(p for p in s2["providers"] if p["id"] == "x")["api_key"] == "••••1234"


async def test_token_mode_and_tenant_isolation(stack, boot):
    boot.host = "0.0.0.0"
    boot.auth_token = "admin-token"
    app = create_app(boot, stack)
    key_b = await create_api_key(stack, "tenant-b", "test")
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://server") as c:
        assert (await c.get("/api/projects")).status_code == 401
        a = (await c.get("/api/projects", headers={"authorization": "Bearer admin-token"})).json()
        b = (await c.get("/api/projects", headers={"authorization": f"Bearer {key_b}"})).json()
        assert a and b and {p["id"] for p in a}.isdisjoint({p["id"] for p in b})


async def test_usage_accounting(client, stack):
    pid = (await client.get("/api/projects")).json()[0]["id"]
    s = (await client.post("/api/sessions", json={"project": pid})).json()
    stack.llm.script("Lead", "ok")
    await client.post(f"/api/sessions/{s['id']}/messages", json={"text": "hi"})
    await asyncio.sleep(0.2)
    u = (await client.get("/api/usage")).json()
    assert any(r["key"] == "lead" and r["prompt"] >= 10 for r in u["by_agent"])
