"""Backup and restore of the data directory (database, skills, optionally workspaces).

SQLite is copied with its online-backup API so a running server can be backed up consistently. Restore refuses
to overwrite an existing database unless told to.
"""

from __future__ import annotations

import io
import json
import sqlite3
import tarfile
import tempfile
import time
from pathlib import Path

from .migrations import LATEST


def _sqlite_snapshot(src: Path, dst: Path) -> None:
    a, b = sqlite3.connect(src), sqlite3.connect(dst)
    try:
        a.backup(b)
    finally:
        a.close()
        b.close()


def create(home: Path, out: Path, with_workspaces: bool = False) -> list[str]:
    """Write a .tar.gz of the data dir; returns the member names."""
    names: list[str] = []
    with tempfile.TemporaryDirectory() as tmp, tarfile.open(out, "w:gz") as tar:
        def add(path: Path, arc: str) -> None:
            tar.add(path, arcname=arc)
            names.append(arc)
        db = home / "stage1.db"
        if db.exists():
            snap = Path(tmp) / "stage1.db"
            _sqlite_snapshot(db, snap)
            add(snap, "stage1.db")
        else:
            raise FileNotFoundError(f"no SQLite database at {db} (PostgreSQL: use pg_dump)")
        for d in ("skills",) + (("workspaces",) if with_workspaces else ()):
            if (home / d).is_dir():
                add(home / d, d)
        meta = json.dumps({"stage1_backup": 1, "schema": LATEST, "when": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "workspaces": with_workspaces}).encode()
        info = tarfile.TarInfo("backup.json")
        info.size, info.mtime = len(meta), int(time.time())
        tar.addfile(info, io.BytesIO(meta))
    return names


def restore(archive: Path, home: Path, force: bool = False) -> dict:
    with tarfile.open(archive) as tar:
        try:
            meta = json.load(tar.extractfile("backup.json"))  # type: ignore[arg-type]
        except (KeyError, TypeError, ValueError) as e:
            raise ValueError("not a STAGE-1 backup") from e
        if meta.get("schema", 0) > LATEST:
            raise ValueError(f"backup is from a newer release (schema {meta['schema']} > {LATEST})")
        if (home / "stage1.db").exists() and not force:
            raise FileExistsError(f"{home / 'stage1.db'} exists; pass --force to replace it (it will be moved to .bak)")
        home.mkdir(parents=True, exist_ok=True)
        if (home / "stage1.db").exists():
            stamp = time.strftime("%Y%m%d-%H%M%S")
            for f in home.glob("stage1.db*"):
                f.rename(f.with_name(f.name + f".{stamp}.bak"))
        for m in tar.getmembers():  # no absolute paths or .. components
            if m.name == "backup.json":
                continue
            if m.name.startswith(("/", "..")) or ".." in Path(m.name).parts:
                raise ValueError(f"unsafe path in backup: {m.name}")
        tar.extractall(home, filter="data", members=[m for m in tar.getmembers() if m.name != "backup.json"])
    return meta
