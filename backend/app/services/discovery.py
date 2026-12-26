"""Automated job discovery service and background tasks with shared public-feed caching."""
from __future__ import annotations

import json
import logging
import threading
import time
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.core import crypto
from app.db import Session, iso, now_iso, parse_dt, session_scope, utcnow
from app.integrations import registry
from app.integrations.base import NormalizedJob
from app.services import activity, jobs as jobs_svc, notifications, plans, system
from app.workers.queue import enqueue, task

log = logging.getLogger(__name__)

# Public API/RSS feeds shared across all users so upstream boards are never hammered per user.
SHARED_CACHE_SOURCES = {"remoteok", "weworkremotely", "remotive", "arbeitnow", "himalayas", "jobicy"}
CACHE_TTL_SECONDS = 900

_FEED_CACHE: Dict[str, Tuple[float, List[NormalizedJob]]] = {}
_CACHE_LOCK = threading.Lock()


def clear_cache() -> None:
    with _CACHE_LOCK:
        _FEED_CACHE.clear()


def _fetch_with_cache(
    source_key: str,
    adapter,
    config: Dict[str, Any],
    secrets: Dict[str, Any],
    prefs: Dict[str, Any],
    ctx: Dict[str, Any],
) -> List[NormalizedJob]:
    use_cache = source_key in SHARED_CACHE_SOURCES and not secrets and ctx.get("use_cache", True)
    if not use_cache:
        return adapter.fetch(config, secrets, prefs, ctx)
    cache_key = f"{source_key}:{json.dumps(config or {}, sort_keys=True)}"
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _FEED_CACHE.get(cache_key)
        if cached and now - cached[0] < CACHE_TTL_SECONDS:
            return list(cached[1])
    fetched = adapter.fetch(config, secrets, prefs, ctx)
    with _CACHE_LOCK:
        _FEED_CACHE[cache_key] = (time.monotonic(), list(fetched))
    return fetched


def run_discovery_for_user(
    user_id: str,
    *,
    source_key: Optional[str] = None,
    trigger: str = "schedule",
    use_cache: bool = True,
) -> Dict[str, Any]:
    started = time.perf_counter()
    with session_scope() as db:
        user = db.get("users", user_id)
        if not user or not user["is_active"]:
            return {"sources": 0, "fetched": 0, "new_jobs": 0, "errors": 0}
        auto_cfg = notifications.get_automation_settings(db, user_id)
        prefs = db.find_one("job_preferences", {"user_id": user_id}) or db.insert("job_preferences", {"user_id": user_id})
        where: Dict[str, Any] = {"user_id": user_id, "enabled": True}
        if source_key:
            where["source_key"] = source_key
        conns = db.find("platform_connections", where)
        run = db.insert(
            "automation_runs",
            {"user_id": user_id, "kind": "discovery", "trigger": trigger, "status": "running"},
        )
        run_id = run["id"]

    total_fetched = 0
    total_attached = 0
    new_user_job_ids: List[str] = []
    source_stats: Dict[str, Any] = {}
    errors = 0
    attempted = 0

    for conn in conns:
        sk = conn["source_key"]
        adapter = registry.get_source(sk)
        if adapter is None or adapter.kind == "channel" or not adapter.supports_discovery:
            continue
        attempted += 1
        cfg = conn.get("config") or {}
        secrets = crypto.decrypt_json(conn.get("secrets_encrypted"))
        try:
            normalized = _fetch_with_cache(sk, adapter, cfg, secrets, prefs, {"user_id": user_id, "use_cache": use_cache})
            total_fetched += len(normalized)
            with session_scope() as db:
                upserted = jobs_svc.upsert_jobs(db, normalized, sk)
                attached_rows = jobs_svc.attach_jobs(db, user_id, upserted, sk, apply_filters=True)
                new_ids = [r["id"] for r in attached_rows]
                new_user_job_ids.extend(new_ids)
                total_attached += len(new_ids)
                ts = now_iso()
                db.update(
                    "platform_connections",
                    conn["id"],
                    {
                        "status": "connected",
                        "last_sync_at": ts,
                        "last_success_at": ts,
                        "last_error": "",
                        "jobs_found_total": int(conn.get("jobs_found_total") or 0) + len(new_ids),
                    },
                    user_id=user_id,
                )
            source_stats[sk] = {"fetched": len(normalized), "attached": len(new_ids), "ok": True}
        except Exception as exc:  # noqa: BLE001
            errors += 1
            err_msg = str(exc)[:1000]
            log.warning("Discovery failed for user %s source %s: %s", user_id, sk, err_msg)
            source_stats[sk] = {"ok": False, "error": err_msg}
            with session_scope() as db:
                db.update(
                    "platform_connections",
                    conn["id"],
                    {"status": "error", "last_sync_at": now_iso(), "last_error": err_msg},
                    user_id=user_id,
                )
                activity.record(
                    db,
                    user_id=user_id,
                    actor="worker",
                    category="discovery",
                    action="source_error",
                    level="warning",
                    message=f"{adapter.name} sync failed: {err_msg}",
                    entity_type="platform_connection",
                    entity_id=conn["id"],
                    run_id=run_id,
                    data={"source": sk},
                )

    status = "succeeded"
    if attempted > 0 and errors == attempted:
        status = "failed"
    elif errors > 0:
        status = "partial"

    elapsed_ms = int((time.perf_counter() - started) * 1000)
    summary_stats = {
        "sources": attempted,
        "fetched": total_fetched,
        "new_jobs": total_attached,
        "errors": errors,
        "by_source": source_stats,
    }
    with session_scope() as db:
        user = db.get("users", user_id) or {"role": "user", "plan": "free"}
        global_cfg = system.get_global_settings(db)
        min_interval = max(
            plans.limit(user, "min_discovery_interval_minutes"),
            int(global_cfg.get("discovery_min_interval_minutes", 15)),
        )
        interval = max(min_interval, int(auto_cfg.get("discovery_interval_minutes") or 120))
        if not source_key or not auto_cfg.get("next_discovery_at"):
            db.update(
                "automation_settings",
                auto_cfg["id"],
                {
                    "last_discovery_at": now_iso(),
                    "next_discovery_at": iso(utcnow() + timedelta(minutes=interval)),
                },
                user_id=user_id,
            )
        db.update(
            "automation_runs",
            run_id,
            {
                "status": status,
                "finished_at": now_iso(),
                "duration_ms": elapsed_ms,
                "stats": summary_stats,
                "error": f"{errors} source(s) failed" if errors else "",
            },
        )
        activity.record(
            db,
            user_id=user_id,
            actor="worker",
            category="discovery",
            action="completed",
            level="warning" if status in ("partial", "failed") else "info",
            message=f"Scanned {attempted} source{'s' if attempted != 1 else ''}: {total_attached} new job{'s' if total_attached != 1 else ''} added ({total_fetched} seen)",
            run_id=run_id,
            data={"sources": attempted, "fetched": total_fetched, "new_jobs": total_attached, "errors": errors},
        )
        if new_user_job_ids and auto_cfg.get("matching_enabled", True):
            enqueue(
                db,
                "matching.user",
                {"user_id": user_id, "user_job_ids": new_user_job_ids},
                user_id=user_id,
                priority=40,
            )
    return summary_stats


def enqueue_due_users(db: Session) -> int:
    """Enqueue ``discovery.user`` for all active users due for a discovery pass."""
    global_cfg = system.get_global_settings(db)
    if global_cfg.get("maintenance_mode"):
        return 0
    global_min = int(global_cfg.get("discovery_min_interval_minutes", 15))
    now = utcnow()
    rows = db.all("SELECT * FROM automation_settings WHERE discovery_enabled = ?", [True])
    enqueued = 0
    for s in rows:
        uid = s["user_id"]
        pause_until = parse_dt(s.get("pause_until"))
        if pause_until and pause_until > now:
            continue
        user = db.get("users", uid)
        if not user or not user["is_active"]:
            continue
        next_at = parse_dt(s.get("next_discovery_at"))
        if next_at and next_at > now:
            continue
        last_at = parse_dt(s.get("last_discovery_at"))
        min_interval = max(
            int(s.get("discovery_interval_minutes") or 120),
            plans.limit(user, "min_discovery_interval_minutes"),
            global_min,
        )
        if last_at and (last_at + timedelta(minutes=min_interval)) > now:
            continue
        task_row = enqueue(
            db,
            "discovery.user",
            {"user_id": uid, "trigger": "schedule"},
            user_id=uid,
            priority=50,
            dedupe_key=f"discovery.user:{uid}",
        )
        if task_row:
            enqueued += 1
    return enqueued


@task("discovery.user")
def discovery_user_task(payload: Dict[str, Any], ctx) -> None:
    user_id = payload.get("user_id") or ctx.user_id
    if not user_id:
        return
    run_discovery_for_user(
        user_id,
        source_key=payload.get("source_key"),
        trigger=payload.get("trigger") or "schedule",
    )


@task("discovery.tick")
def discovery_tick_task(payload: Dict[str, Any], ctx) -> None:
    with session_scope() as db:
        count = enqueue_due_users(db)
    if count:
        log.info("discovery.tick enqueued %s user(s)", count)
