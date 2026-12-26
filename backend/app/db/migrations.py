"""Schema migrations.

Migration 1 creates every table declared in :mod:`app.db.schema`.  Later
migrations are appended to ``MIGRATIONS`` as ``(version, description, fn)``
where ``fn(session)`` performs idempotent changes (e.g. ``ALTER TABLE``).
Run with ``python -m app.cli migrate`` (also executed automatically at API
start-up unless ``AUTO_MIGRATE=false``).
"""
from __future__ import annotations

import logging
from typing import Callable, List, Tuple

from app.db.core import Database, Session, now_iso
from app.db.schema import TABLES, render_create_table

log = logging.getLogger(__name__)


def _m001_initial(db: Session) -> None:
    dialect = "postgres" if db.is_postgres else "sqlite"
    for table in TABLES:
        for stmt in render_create_table(table, dialect):
            db.execute(stmt)


def add_column(db: Session, table: str, column_sql: str) -> None:
    """Helper for future migrations: idempotently add a column."""
    name = column_sql.split()[0]
    if db.is_postgres:
        db.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column_sql}")
        return
    cols = [r["name"] for r in db.all(f"PRAGMA table_info({table})")]
    if name not in cols:
        db.execute(f"ALTER TABLE {table} ADD COLUMN {column_sql}")


MIGRATIONS: List[Tuple[int, str, Callable[[Session], None]]] = [
    (1, "initial schema", _m001_initial),
]


def migrate(database: Database) -> List[int]:
    applied: List[int] = []
    with database.session() as db:
        db.execute("CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, description TEXT, applied_at TEXT)")
    with database.session() as db:
        done = {int(r["version"]) for r in db.all("SELECT version FROM schema_migrations")}
    for version, description, fn in MIGRATIONS:
        if version in done:
            continue
        with database.session() as db:
            log.info("Applying migration %s: %s", version, description)
            fn(db)
            db.execute(
                "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                [version, description, now_iso()],
            )
        applied.append(version)
    return applied
