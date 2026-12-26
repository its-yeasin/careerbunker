"""Multi-threaded background worker and leader-elected scheduler."""
from __future__ import annotations

import logging
import signal
import threading
from datetime import datetime, timedelta, timezone
from typing import Dict, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from app.core.config import settings
from app.db import Session, iso, now_iso, parse_dt, session_scope, utcnow
from app.services import system
from app.workers import queue, tasks

log = logging.getLogger("careerbunker.worker")

STOP = threading.Event()
HEARTBEAT_INTERVAL = 30
SCHEDULER_LOCK_NAME = "careerbunker_scheduler"
SCHEDULER_LOCK_TTL = 90
_LAST_REMINDERS_KEY = "sched_last_reminders"
_LAST_MAINTENANCE_KEY = "sched_last_maintenance"


def _write_heartbeat() -> None:
    try:
        with session_scope() as db:
            system.set_setting(db, "worker_heartbeat", {"worker_id": queue.WORKER_ID, "at": now_iso()})
    except Exception as exc:  # noqa: BLE001
        log.warning("Failed to write worker heartbeat: %s", exc)


def _acquire_lock(db: Session, name: str, ttl_seconds: int = SCHEDULER_LOCK_TTL, owner: Optional[str] = None) -> bool:
    who = owner or queue.WORKER_ID
    now = utcnow()
    now_s = iso(now)
    exp_s = iso(now + timedelta(seconds=ttl_seconds))
    db.execute(
        "INSERT INTO locks (name, owner, expires_at) VALUES (?, ?, ?) "
        "ON CONFLICT (name) DO UPDATE SET owner = excluded.owner, expires_at = excluded.expires_at "
        "WHERE locks.expires_at < ? OR locks.owner = ?",
        [name, who, exp_s, now_s, who],
    )
    row = db.one("SELECT owner, expires_at FROM locks WHERE name = ?", [name])
    return bool(row and row.get("owner") == who)


def _user_tz(tz_name: Optional[str]):
    if tz_name:
        try:
            return ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, KeyError, ValueError):
            pass
    return timezone.utc


def _scheduler_tick(now: Optional[datetime] = None, *, ignore_lock: bool = False) -> Dict[str, int]:
    """One scheduler iteration: enqueue discovery, digests, reminders, cleanup, stale recovery."""
    current = now or utcnow()
    enqueued = {"discovery": 0, "digests": 0, "reminders": 0, "maintenance": 0, "recovered": 0}
    with session_scope() as db:
        if not ignore_lock and not _acquire_lock(db, SCHEDULER_LOCK_NAME, SCHEDULER_LOCK_TTL):
            return enqueued

        enqueued["recovered"] = queue.recover_stale(db, older_than_minutes=30)

        if queue.enqueue(db, "discovery.tick", {}, priority=40, dedupe_key="scheduler:discovery.tick"):
            enqueued["discovery"] += 1

        last_rem = parse_dt(system.get_setting(db, _LAST_REMINDERS_KEY))
        if not last_rem or (current - last_rem).total_seconds() >= 15 * 60:
            if queue.enqueue(db, "reminders.interviews", {}, priority=60, dedupe_key="scheduler:reminders.interviews"):
                enqueued["reminders"] += 1
            system.set_setting(db, _LAST_REMINDERS_KEY, iso(current))

        last_maint = parse_dt(system.get_setting(db, _LAST_MAINTENANCE_KEY))
        if not last_maint or (current - last_maint).total_seconds() >= 60 * 60:
            if queue.enqueue(db, "maintenance.cleanup", {}, priority=90, dedupe_key="scheduler:maintenance.cleanup"):
                enqueued["maintenance"] += 1
            system.set_setting(db, _LAST_MAINTENANCE_KEY, iso(current))

        # Per-user daily digests at their local digest_hour.
        digest_rows = db.all("SELECT * FROM automation_settings WHERE daily_digest = ?", [True])
        for s in digest_rows:
            pause_until = parse_dt(s.get("pause_until"))
            if pause_until and pause_until > current:
                continue
            uid = s["user_id"]
            user = db.get("users", uid)
            if not user or not user["is_active"]:
                continue
            tz = _user_tz(user.get("timezone"))
            local_now = current.astimezone(tz)
            target_hour = int(s.get("digest_hour") if s.get("digest_hour") is not None else 8)
            if local_now.hour != target_hour:
                continue
            last_digest = parse_dt(s.get("last_digest_at"))
            if last_digest and last_digest.astimezone(tz).date() == local_now.date():
                continue
            local_date = local_now.date().isoformat()
            if queue.enqueue(
                db,
                "digest.user",
                {"user_id": uid, "date": local_date},
                user_id=uid,
                priority=70,
                dedupe_key=f"digest.user:{uid}:{local_date}",
            ):
                enqueued["digests"] += 1

    return enqueued


def _worker_loop(idx: int) -> None:
    idle_sleep = 0.5
    max_sleep = max(0.5, float(settings.worker_poll_seconds or 2))
    db_obj = queue.get_database()
    while not STOP.is_set():
        row = None
        try:
            with db_obj.session() as db:
                row = queue.claim_next(db)
        except Exception as exc:  # noqa: BLE001
            log.warning("Worker-%d claim error: %s", idx, exc)
            STOP.wait(max_sleep)
            continue
        if row is None:
            STOP.wait(idle_sleep)
            idle_sleep = min(max_sleep, idle_sleep * 1.5)
            continue
        idle_sleep = 0.5
        try:
            queue.run_task(row)
        except Exception as exc:  # noqa: BLE001
            log.exception("Worker-%d unhandled error executing task %s: %s", idx, row.get("id"), exc)


def _heartbeat_loop() -> None:
    while not STOP.is_set():
        _write_heartbeat()
        STOP.wait(HEARTBEAT_INTERVAL)


def _scheduler_loop() -> None:
    tick_seconds = max(10, int(settings.scheduler_tick_seconds or 60))
    while not STOP.is_set():
        try:
            _scheduler_tick()
        except Exception as exc:  # noqa: BLE001
            log.exception("Scheduler tick error: %s", exc)
        STOP.wait(tick_seconds)


def _install_signals() -> None:
    if threading.current_thread() is not threading.main_thread():
        return

    def _handle(signum, _frame):
        log.info("Received signal %s — shutting down gracefully", signum)
        STOP.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, _handle)
        except (ValueError, OSError):
            pass


def run_forever(*, with_scheduler: bool = True, concurrency: Optional[int] = None) -> None:
    """Start worker threads, heartbeat thread, and optional leader-elected scheduler."""
    tasks.load_all()
    STOP.clear()
    _install_signals()
    workers_n = max(1, int(concurrency or settings.worker_concurrency or 4))
    log.info("Starting CareerBunker worker %s (concurrency=%d, scheduler=%s)", queue.WORKER_ID, workers_n, with_scheduler)

    threads = [threading.Thread(target=_heartbeat_loop, name="cb-heartbeat", daemon=True)]
    for i in range(workers_n):
        threads.append(threading.Thread(target=_worker_loop, args=(i + 1,), name=f"cb-worker-{i + 1}", daemon=True))
    if with_scheduler:
        threads.append(threading.Thread(target=_scheduler_loop, name="cb-scheduler", daemon=True))

    for t in threads:
        t.start()
    try:
        while not STOP.is_set():
            STOP.wait(1.0)
    finally:
        STOP.set()
        for t in threads:
            t.join(timeout=5.0)
        log.info("CareerBunker worker stopped")


def run_scheduler_only() -> None:
    """Run only the leader-elected scheduler loop (no task execution threads)."""
    tasks.load_all()
    STOP.clear()
    _install_signals()
    log.info("Starting CareerBunker scheduler (%s)", queue.WORKER_ID)
    try:
        _scheduler_loop()
    finally:
        STOP.set()
        log.info("CareerBunker scheduler stopped")


def run_once(*, max_tasks: int = 100) -> int:
    """Run one heartbeat, one scheduler tick, and drain due queued tasks synchronously."""
    tasks.load_all()
    _write_heartbeat()
    _scheduler_tick()
    return queue.run_pending(max_tasks=max_tasks)
