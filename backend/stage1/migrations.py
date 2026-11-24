"""Versioned schema migrations.

``metadata.create_all`` creates missing tables on a fresh database. Anything that changes an existing table
or its stored data goes here as a numbered step. Steps run once, in order, inside one transaction, and the
applied version is stored in ``kv`` under ``schema_version``. A database written by a newer release is
refused instead of being silently downgraded.

To add a migration: append ``(N, "what it does", fn)`` to ``MIGRATIONS``; ``fn(conn)`` is a sync function
that receives a SQLAlchemy ``Connection`` (use ``conn.exec_driver_sql`` / Core constructs).
"""

from __future__ import annotations

import logging
from collections.abc import Callable

from sqlalchemy import Connection, inspect, text

log = logging.getLogger("stage1.migrations")


def _add_usage_task_column(conn: Connection) -> None:
    """Usage rows can name the task they belong to, for per-task cost reports."""
    cols = {c["name"] for c in inspect(conn).get_columns("usage")}
    if "task" not in cols:
        conn.exec_driver_sql("ALTER TABLE usage ADD COLUMN task VARCHAR(64)")


MIGRATIONS: list[tuple[int, str, Callable[[Connection], None]]] = [
    (1, "usage.task column", _add_usage_task_column),
]

LATEST = MIGRATIONS[-1][0] if MIGRATIONS else 0


class SchemaTooNew(RuntimeError):
    pass


def migrate(conn: Connection) -> list[int]:
    """Apply pending migrations; returns the versions applied."""
    conn.exec_driver_sql("CREATE TABLE IF NOT EXISTS kv (key VARCHAR(200) PRIMARY KEY, value TEXT NOT NULL)")
    row = conn.execute(text("SELECT value FROM kv WHERE key = 'schema_version'")).first()
    current = int(row[0]) if row else 0
    if current > LATEST:
        raise SchemaTooNew(f"database schema is version {current}, this release only knows up to {LATEST}; upgrade STAGE-1")
    applied: list[int] = []
    for version, label, fn in MIGRATIONS:
        if version <= current:
            continue
        log.info("migration %d: %s", version, label)
        fn(conn)
        applied.append(version)
        current = version
        conn.execute(text("DELETE FROM kv WHERE key = 'schema_version'"))
        conn.execute(text("INSERT INTO kv (key, value) VALUES ('schema_version', :v)"), {"v": str(current)})
    if not row and not applied:
        conn.execute(text("INSERT INTO kv (key, value) VALUES ('schema_version', :v)"), {"v": str(LATEST)})
    return applied
