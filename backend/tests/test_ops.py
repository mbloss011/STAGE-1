"""Backup/restore, team bundles, project init."""

import sqlite3
import tarfile

import httpx
import pytest

from stage1 import backup
from stage1.api import create_app
from stage1.core import DEFAULT_TENANT as T


def make_home(tmp_path):
    home = tmp_path / "home"
    (home / "skills" / "x").mkdir(parents=True)
    (home / "skills" / "x" / "SKILL.md").write_text("hi")
    c = sqlite3.connect(home / "stage1.db")
    c.execute("CREATE TABLE t (v TEXT)")
    c.execute("INSERT INTO t VALUES ('keep me')")
    c.commit()
    c.close()
    return home


def test_backup_and_restore_roundtrip(tmp_path):
    home = make_home(tmp_path)
    out = tmp_path / "b.tar.gz"
    names = backup.create(home, out)
    assert "stage1.db" in names and "skills" in names
    new = tmp_path / "new"
    backup.restore(out, new)
    assert sqlite3.connect(new / "stage1.db").execute("SELECT v FROM t").fetchone() == ("keep me",)
    assert (new / "skills" / "x" / "SKILL.md").read_text() == "hi"
    with pytest.raises(FileExistsError):
        backup.restore(out, new)
    backup.restore(out, new, force=True)
    assert list(new.glob("stage1.db.*.bak"))


def test_restore_rejects_foreign_and_unsafe_archives(tmp_path):
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as t:
        t.add(__file__, arcname="x.py")
    with pytest.raises(ValueError):
        backup.restore(bad, tmp_path / "h")


async def test_team_export_import(stack, boot):
    app = create_app(boot, stack)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://127.0.0.1") as c:
        bundle = (await c.get("/api/team/export")).json()
        assert bundle["stage1_team"] == 1 and any(a["id"] == "builder" for a in bundle["agents"])
        bundle["agents"].append({"id": "x1", "name": "Docs Writer", "role": "specialist", "builtin": True})
        r = (await c.post("/api/team/import", json=bundle)).json()
        assert "Docs Writer" in r["added"]
        got = await stack.db.get(T, "agent", "x1", __import__("stage1.models", fromlist=["AgentProfile"]).AgentProfile)
        assert got and got.builtin is False  # imported agents are never built-ins
        assert (await c.post("/api/team/import", json={"nope": 1})).status_code == 400
