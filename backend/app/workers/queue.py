"""Durable, database-backed task queue.

No Redis required: tasks live in the ``tasks`` table and are claimed
atomically (``FOR UPDATE SKIP LOCKED`` on PostgreSQL, single-writer
transactions on SQLite), so any number of worker processes can run safely.

Register handlers with ``@task("kind")`` and enqueue with
``enqueue(db, "kind", {...})``.  Handlers receive ``(payload: dict, ctx: TaskContext)``.
"""
from __future__ import annotations

import logging
import os
import socket
import traceback
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Callable, Dict, Optional

from app.core.config import settings
from app.db import Session, get_database, iso, now_iso, utcnow

log = logging.getLogger("careerbunker.queue")

Handler = Callable[[Dict[str, Any], "TaskContext"], Any]
HANDLERS: Dict[str, Handler] = {}

WORKER_ID = f"{socket.gethostname()}:{os.getpid()}"


@dataclass
class TaskContext:
    task_id: str
    kind: str
    attempt: int
    user_id: Optional[str]


def task(kind: str) -> Callable[[Handler], Handler]:
    def deco(fn: Handler) -> Handler:
        HANDLERS[kind] = fn
        return fn

    return deco


def enqueue(
    db: Session,
    kind: str,
    payload: Optional[Dict[str, Any]] = None,
    *,
    user_id: Optional[str] = None,
    delay_seconds: int = 0,
    priority: int = 100,
    max_attempts: int = 3,
    dedupe_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Queue a task inside the caller's transaction.

    With ``dedupe_key``, the task is skipped if an identical key is already queued or running.
    """
    if dedupe_key:
        existing = db.one(
            "SELECT id FROM tasks WHERE dedupe_key = ? AND status IN ('queued', 'running') LIMIT 1", [dedupe_key]
        )
        if existing:
            return None
    run_at = utcnow() + timedelta(seconds=max(0, delay_seconds))
    row = db.insert(
        "tasks",
        {
            "kind": kind,
            "payload": payload or {},
            "status": "queued",
            "queue_priority": priority,
            "run_at": iso(run_at),
            "max_attempts": max_attempts,
            "user_id": user_id,
            "dedupe_key": dedupe_key,
        },
    )
    return row


def claim_next(db: Session) -> Optional[Dict[str, Any]]:
    now = now_iso()
    if db.is_postgres:
        return db.one(
            "UPDATE tasks SET status = 'running', locked_by = ?, locked_at = ?, attempts = attempts + 1, updated_at = ? "
            "WHERE id = (SELECT id FROM tasks WHERE status = 'queued' AND run_at <= ? "
            "ORDER BY queue_priority, run_at LIMIT 1 FOR UPDATE SKIP LOCKED) RETURNING *",
            [WORKER_ID, now, now, now],
        )
    return db.one(
        "UPDATE tasks SET status = 'running', locked_by = ?, locked_at = ?, attempts = attempts + 1, updated_at = ? "
        "WHERE id = (SELECT id FROM tasks WHERE status = 'queued' AND run_at <= ? "
        "ORDER BY queue_priority, run_at LIMIT 1) RETURNING *",
        [WORKER_ID, now, now, now],
    )


def run_task(row: Dict[str, Any]) -> bool:
    """Execute a claimed task. Returns True on success."""
    database = get_database()
    handler = HANDLERS.get(row["kind"])
    ctx = TaskContext(task_id=row["id"], kind=row["kind"], attempt=int(row["attempts"]), user_id=row.get("user_id"))
    if handler is None:
        with database.session() as db:
            db.update("tasks", row["id"], {"status": "dead", "last_error": f"No handler for {row['kind']}", "finished_at": now_iso()})
        log.error("No handler registered for task kind %s", row["kind"])
        return False
    try:
        handler(row.get("payload") or {}, ctx)
    except Exception as exc:  # noqa: BLE001
        err = f"{type(exc).__name__}: {exc}"
        tb = traceback.format_exc(limit=8)
        log.warning("Task %s (%s) failed on attempt %s: %s", row["id"], row["kind"], row["attempts"], err)
        with database.session() as db:
            if int(row["attempts"]) >= int(row["max_attempts"]):
                db.update("tasks", row["id"], {"status": "dead", "last_error": tb[-4000:], "finished_at": now_iso()})
            else:
                backoff = 30 * (4 ** (int(row["attempts"]) - 1))  # 30s, 2m, 8m, ...
                db.update(
                    "tasks",
                    row["id"],
                    {"status": "queued", "last_error": tb[-4000:], "run_at": iso(utcnow() + timedelta(seconds=backoff)), "locked_by": None},
                )
        return False
    with database.session() as db:
        db.update("tasks", row["id"], {"status": "succeeded", "finished_at": now_iso(), "last_error": ""})
    return True


def run_pending(max_tasks: int = 100) -> int:
    """Drain due tasks synchronously in this process (tests, CLI, embedded mode)."""
    count = 0
    database = get_database()
    while count < max_tasks:
        with database.session() as db:
            row = claim_next(db)
        if not row:
            break
        run_task(row)
        count += 1
    return count


def recover_stale(db: Session, older_than_minutes: int = 30) -> int:
    """Requeue tasks whose worker died mid-run."""
    cutoff = iso(utcnow() - timedelta(minutes=older_than_minutes))
    return db.execute(
        "UPDATE tasks SET status = 'queued', locked_by = NULL WHERE status = 'running' AND locked_at < ?", [cutoff]
    )


def purge_finished(db: Session, older_than_days: int = 14) -> int:
    cutoff = iso(utcnow() - timedelta(days=older_than_days))
    return db.execute("DELETE FROM tasks WHERE status IN ('succeeded', 'dead') AND updated_at < ?", [cutoff])


def stats(db: Session) -> Dict[str, int]:
    rows = db.all("SELECT status, COUNT(*) AS n FROM tasks GROUP BY status")
    return {r["status"]: int(r["n"]) for r in rows}


def is_eager() -> bool:
    return settings.is_test
