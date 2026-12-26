"""Periodic database hygiene and retention cleanup task."""
from __future__ import annotations

import logging
import time
from datetime import timedelta
from typing import Any, Dict

from app.core import ratelimit
from app.core.config import settings
from app.db import iso, now_iso, session_scope, utcnow
from app.services import activity
from app.workers import queue
from app.workers.queue import task

log = logging.getLogger(__name__)


def run_cleanup() -> Dict[str, Any]:
    started = time.perf_counter()
    now = utcnow()
    now_s = iso(now)
    log_cutoff = iso(now - timedelta(days=max(1, settings.log_retention_days)))
    job_cutoff = iso(now - timedelta(days=max(7, settings.job_retention_days)))
    session_cutoff = iso(now - timedelta(days=7))
    token_cutoff = iso(now - timedelta(days=2))

    rate_deleted = ratelimit.cleanup()

    with session_scope() as db:
        tasks_purged = queue.purge_finished(db, older_than_days=14)
        sessions_deleted = db.execute(
            "DELETE FROM auth_sessions WHERE (expires_at < ?) OR (revoked_at IS NOT NULL AND revoked_at < ?)",
            [session_cutoff, session_cutoff],
        )
        tokens_deleted = db.execute(
            "DELETE FROM user_tokens WHERE (expires_at < ?) OR (used_at IS NOT NULL AND used_at < ?)",
            [token_cutoff, token_cutoff],
        )
        notifications_deleted = db.execute(
            "DELETE FROM notifications WHERE read_at IS NOT NULL AND read_at < ?",
            [log_cutoff],
        )
        logs_deleted = db.execute(
            "DELETE FROM activity_logs WHERE created_at < ?",
            [log_cutoff],
        )
        locks_deleted = db.execute(
            "DELETE FROM locks WHERE expires_at < ?",
            [now_s],
        )
        jobs_expired = db.execute(
            "UPDATE jobs SET is_active = ?, updated_at = ? "
            "WHERE is_active = ? AND ("
            "  (expires_at IS NOT NULL AND expires_at < ?) OR "
            "  (expires_at IS NULL AND posted_at IS NOT NULL AND posted_at < ? "
            "   AND id NOT IN (SELECT job_id FROM applications WHERE job_id IS NOT NULL))"
            ")",
            [False, now_s, True, now_s, job_cutoff],
        )

        stats = {
            "tasks_purged": tasks_purged,
            "rate_limits_deleted": rate_deleted,
            "sessions_deleted": sessions_deleted,
            "tokens_deleted": tokens_deleted,
            "notifications_deleted": notifications_deleted,
            "activity_logs_deleted": logs_deleted,
            "locks_deleted": locks_deleted,
            "jobs_expired": jobs_expired,
        }
        elapsed_ms = int((time.perf_counter() - started) * 1000)
        db.insert(
            "automation_runs",
            {
                "user_id": None,
                "kind": "maintenance",
                "trigger": "schedule",
                "status": "succeeded",
                "finished_at": now_iso(),
                "duration_ms": elapsed_ms,
                "stats": stats,
            },
        )
        activity.record(
            db,
            user_id=None,
            actor="worker",
            category="automation",
            action="maintenance_cleanup",
            message=f"Cleanup complete: {tasks_purged} tasks, {sessions_deleted} sessions, {jobs_expired} expired jobs",
            data=stats,
        )
    return stats


@task("maintenance.cleanup")
def maintenance_cleanup_task(payload: Dict[str, Any], ctx) -> None:
    run_cleanup()
