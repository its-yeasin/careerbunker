"""Platform administration endpoints (every route requires role=admin)."""
from __future__ import annotations

import re
from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, Page, require_admin
from app.core.config import settings
from app.core.errors import AppError, Conflict, NotFound
from app.db import Session, get_db, iso, now_iso, parse_dt, utcnow
from app.services import activity, ai, plans, storage, system
from app.services.accounts import public_user
from app.workers import queue

router = APIRouter(prefix="/admin", tags=["admin"])


class AdminUpdateUserIn(BaseModel):
    role: Optional[str] = None
    plan: Optional[str] = None
    is_active: Optional[bool] = None
    email_verified: Optional[bool] = None


class AdminSettingsIn(BaseModel):
    registration_open: Optional[bool] = None
    maintenance_mode: Optional[bool] = None
    maintenance_message: Optional[str] = Field(None, max_length=1000)
    default_plan: Optional[str] = None
    global_auto_apply_enabled: Optional[bool] = None
    discovery_min_interval_minutes: Optional[int] = Field(None, ge=5, le=10080)
    announcement: Optional[str] = Field(None, max_length=1000)


class MaintenanceIn(BaseModel):
    action: str
    older_than_days: int = Field(14, ge=0, le=365)


def _worker_info(db: Session) -> Dict[str, Any]:
    hb = system.get_setting(db, "worker_heartbeat", None)
    last_hb = hb.get("at") if isinstance(hb, dict) else None
    alive = False
    if last_hb:
        dt = parse_dt(last_hb)
        if dt and (utcnow() - dt).total_seconds() <= 120:
            alive = True
    return {"alive": alive, "last_heartbeat": last_hb}


def _signups_trend(db: Session) -> List[Dict[str, Any]]:
    now = utcnow()
    days = [(now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(13, -1, -1)]
    counts = {d: 0 for d in days}
    since = f"{days[0]}T00:00:00Z"
    for row in db.all("SELECT created_at FROM users WHERE created_at >= ?", [since]):
        day = str(row.get("created_at") or "")[:10]
        if day in counts:
            counts[day] += 1
    return [{"date": d, "count": counts[d]} for d in days]


@router.get("/overview")
def overview(_admin: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    now = utcnow()
    since_24h = iso(now - timedelta(hours=24))
    since_7d = iso(now - timedelta(days=7))

    total_users = db.count("users")
    active_users = db.count("users", {"is_active": True})
    new_users_7d = int(db.scalar("SELECT COUNT(*) FROM users WHERE created_at >= ?", [since_7d]) or 0)
    by_plan = {"free": 0, "pro": 0, "team": 0}
    for row in db.all("SELECT plan, COUNT(*) AS n FROM users GROUP BY plan"):
        by_plan[row["plan"]] = int(row["n"])

    jobs_total = db.count("jobs")
    jobs_active = db.count("jobs", {"is_active": True})
    jobs_new_24h = int(db.scalar("SELECT COUNT(*) FROM jobs WHERE created_at >= ?", [since_24h]) or 0)

    apps_total = db.count("applications")
    apps_submitted_7d = int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE submitted_at IS NOT NULL AND submitted_at >= ?",
            [since_7d],
        )
        or 0
    )

    task_stats = queue.stats(db)
    tasks_summary = {
        "queued": task_stats.get("queued", 0),
        "running": task_stats.get("running", 0),
        "failed": task_stats.get("failed", 0),
        "dead": task_stats.get("dead", 0),
    }

    run_rows = db.all(
        "SELECT status, COUNT(*) AS n FROM automation_runs WHERE started_at >= ? GROUP BY status",
        [since_24h],
    )
    run_map = {r["status"]: int(r["n"]) for r in run_rows}
    runs_24h = {"succeeded": run_map.get("succeeded", 0), "failed": run_map.get("failed", 0)}

    return {
        "users": {"total": total_users, "active": active_users, "new_7d": new_users_7d, "by_plan": by_plan},
        "jobs": {"total": jobs_total, "active": jobs_active, "new_24h": jobs_new_24h},
        "applications": {"total": apps_total, "submitted_7d": apps_submitted_7d},
        "tasks": tasks_summary,
        "runs_24h": runs_24h,
        "worker": _worker_info(db),
        "signups_trend": _signups_trend(db),
        "system": {
            "version": settings.version,
            "environment": settings.environment,
            "database": "sqlite" if settings.is_sqlite else "postgres",
            "ai": ai.status(),
            "email_enabled": settings.email_enabled,
            "storage": settings.storage_backend,
        },
    }


@router.get("/users")
def list_users(
    q: Optional[str] = Query(None),
    role: Optional[str] = Query(None),
    plan: Optional[str] = Query(None),
    page: Page = Depends(),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    clauses: List[str] = []
    params: List[Any] = []
    if role:
        clauses.append("role = ?")
        params.append(role.strip())
    if plan:
        clauses.append("plan = ?")
        params.append(plan.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(f"({db.ilike('email')} OR {db.ilike('full_name')})")
        params.extend([like, like])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = int(db.scalar(f"SELECT COUNT(*) FROM users{where}", params) or 0)
    rows = db.all(f"SELECT * FROM users{where} ORDER BY created_at DESC LIMIT ? OFFSET ?", [*params, page.limit, page.offset])

    uids = [r["id"] for r in rows]
    job_counts: Dict[str, int] = {}
    app_counts: Dict[str, int] = {}
    if uids:
        ph = ", ".join("?" for _ in uids)
        for r in db.all(f"SELECT user_id, COUNT(*) AS n FROM user_jobs WHERE user_id IN ({ph}) GROUP BY user_id", uids):
            job_counts[r["user_id"]] = int(r["n"])
        for r in db.all(f"SELECT user_id, COUNT(*) AS n FROM applications WHERE user_id IN ({ph}) GROUP BY user_id", uids):
            app_counts[r["user_id"]] = int(r["n"])

    items = []
    for u in rows:
        item = public_user(u)
        item["jobs_count"] = job_counts.get(u["id"], 0)
        item["applications_count"] = app_counts.get(u["id"], 0)
        items.append(item)
    return page.wrap(items, total)


@router.get("/users/{user_id}")
def get_user(user_id: str, _admin: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    user = db.get("users", user_id)
    if not user:
        raise NotFound("User not found.")
    stats = {
        "jobs": db.count("user_jobs", {"user_id": user_id}),
        "applications": db.count("applications", {"user_id": user_id}),
        "submitted": int(
            db.scalar("SELECT COUNT(*) FROM applications WHERE user_id = ? AND submitted_at IS NOT NULL", [user_id]) or 0
        ),
        "resumes": db.count("resumes", {"user_id": user_id}),
        "connections": db.count("platform_connections", {"user_id": user_id}),
        "interviews": db.count("interviews", {"user_id": user_id}),
        "offers": db.count("offers", {"user_id": user_id}),
    }
    recent_activity = db.find("activity_logs", {"user_id": user_id}, order_by="created_at DESC", limit=25)
    return {"user": public_user(user), "stats": stats, "recent_activity": recent_activity}


@router.patch("/users/{user_id}")
def update_user(
    user_id: str,
    body: AdminUpdateUserIn,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get("users", user_id)
    if not target:
        raise NotFound("User not found.")
    data = body.model_dump(exclude_unset=True)
    updates: Dict[str, Any] = {}

    if "role" in data and data["role"] is not None:
        new_role = str(data["role"]).strip().lower()
        if new_role not in ("user", "admin"):
            raise AppError("Role must be 'user' or 'admin'.", code="invalid_role")
        if target.get("role") == "admin" and new_role != "admin":
            active_admins = int(
                db.scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1") or 0
            )
            if user_id == admin["id"] and active_admins <= 1:
                raise Conflict("Cannot demote yourself while you are the last active administrator.", code="last_admin")
            if active_admins <= 1:
                raise Conflict("Cannot demote the last active administrator.", code="last_admin")
        updates["role"] = new_role

    if "plan" in data and data["plan"] is not None:
        new_plan = str(data["plan"]).strip().lower()
        if new_plan not in plans.PLANS:
            raise AppError(f"Unknown plan '{new_plan}'.", code="invalid_plan")
        updates["plan"] = new_plan

    if "is_active" in data and data["is_active"] is not None:
        new_active = bool(data["is_active"])
        if target.get("role") == "admin" and target.get("is_active") and not new_active:
            active_admins = int(
                db.scalar("SELECT COUNT(*) FROM users WHERE role = 'admin' AND is_active = 1") or 0
            )
            if user_id == admin["id"] and active_admins <= 1:
                raise Conflict("Cannot deactivate yourself while you are the last active administrator.", code="last_admin")
            if active_admins <= 1:
                raise Conflict("Cannot deactivate the last active administrator.", code="last_admin")
        updates["is_active"] = new_active
        if not new_active:
            updates["token_version"] = int(target.get("token_version") or 0) + 1
            db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", [now_iso(), user_id])

    if "email_verified" in data and data["email_verified"] is not None:
        if data["email_verified"]:
            updates["email_verified_at"] = target.get("email_verified_at") or now_iso()
        else:
            updates["email_verified_at"] = None

    updated = db.update("users", user_id, updates) if updates else target
    assert updated is not None
    activity.record(
        db,
        user_id=user_id,
        actor="admin",
        category="admin",
        action="user_updated",
        message=f"Admin {admin['email']} updated user {target['email']}",
        entity_type="user",
        entity_id=user_id,
        data={k: v for k, v in updates.items() if k != "token_version"},
    )
    return public_user(updated)


@router.post("/users/{user_id}/revoke-sessions")
def revoke_user_sessions(
    user_id: str,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    target = db.get("users", user_id)
    if not target:
        raise NotFound("User not found.")
    db.update("users", user_id, {"token_version": int(target.get("token_version") or 0) + 1})
    db.execute("UPDATE auth_sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL", [now_iso(), user_id])
    activity.record(
        db,
        user_id=user_id,
        actor="admin",
        category="admin",
        action="sessions_revoked",
        message=f"Admin {admin['email']} revoked sessions for {target['email']}",
        entity_type="user",
        entity_id=user_id,
    )
    return {"ok": True}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: str,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if user_id == admin["id"]:
        raise AppError("You cannot delete your own administrator account.", code="cannot_delete_self", status_code=400)
    target = db.get("users", user_id)
    if not target:
        raise NotFound("User not found.")
    for f in db.find("stored_files", {"user_id": user_id}):
        storage.delete_object(f)
    db.delete("users", user_id)
    activity.record(
        db,
        user_id=None,
        actor="admin",
        category="admin",
        action="user_deleted",
        message=f"Admin {admin['email']} deleted user {target['email']}",
        entity_type="user",
        entity_id=user_id,
    )
    return {"ok": True}


@router.get("/tasks")
def list_tasks(
    status: Optional[str] = Query(None),
    kind: Optional[str] = Query(None),
    page: Page = Depends(),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    clauses: List[str] = []
    params: List[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status.strip())
    if kind:
        clauses.append("kind = ?")
        params.append(kind.strip())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = int(db.scalar(f"SELECT COUNT(*) FROM tasks{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM tasks{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)


@router.post("/tasks/{task_id}/retry")
def retry_task(
    task_id: str,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    row = db.get("tasks", task_id)
    if not row:
        raise NotFound("Task not found.")
    updated = db.update(
        "tasks",
        task_id,
        {
            "status": "queued",
            "attempts": 0,
            "run_at": now_iso(),
            "locked_by": None,
            "locked_at": None,
            "finished_at": None,
            "last_error": "",
        },
    )
    activity.record(
        db,
        user_id=row.get("user_id"),
        actor="admin",
        category="admin",
        action="task_retried",
        message=f"Admin {admin['email']} retried task {row['kind']}",
        entity_type="task",
        entity_id=task_id,
    )
    return updated


@router.delete("/tasks/{task_id}")
def delete_task(
    task_id: str,
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if not db.delete("tasks", task_id):
        raise NotFound("Task not found.")
    return {"ok": True}


@router.get("/runs")
def list_runs(
    kind: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    page: Page = Depends(),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    clauses: List[str] = []
    params: List[Any] = []
    if kind:
        clauses.append("kind = ?")
        params.append(kind.strip())
    if status:
        clauses.append("status = ?")
        params.append(status.strip())
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = int(db.scalar(f"SELECT COUNT(*) FROM automation_runs{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM automation_runs{where} ORDER BY started_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)


@router.get("/activity")
def list_all_activity(
    category: Optional[str] = Query(None),
    level: Optional[str] = Query(None),
    user_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: Page = Depends(),
    _admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    clauses: List[str] = []
    params: List[Any] = []
    if category:
        clauses.append("category = ?")
        params.append(category.strip())
    if level:
        clauses.append("level = ?")
        params.append(level.strip())
    if user_id:
        clauses.append("user_id = ?")
        params.append(user_id.strip())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(f"({db.ilike('action')} OR {db.ilike('message')})")
        params.extend([like, like])
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    total = int(db.scalar(f"SELECT COUNT(*) FROM activity_logs{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM activity_logs{where} ORDER BY created_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)


@router.get("/sources")
def list_sources(_admin: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    registry_meta: Dict[str, Dict[str, str]] = {}
    try:
        from app.integrations import registry  # type: ignore[import-not-found]

        list_fn = getattr(registry, "list_sources", None)
        sources_attr = list_fn() if callable(list_fn) else getattr(registry, "SOURCES", None)
        if isinstance(sources_attr, dict):
            for k, v in sources_attr.items():
                name = v.get("name", k) if isinstance(v, dict) else getattr(v, "name", k)
                kind = v.get("kind", "api") if isinstance(v, dict) else getattr(v, "kind", "api")
                registry_meta[k] = {"name": name, "kind": kind}
        elif isinstance(sources_attr, list):
            for v in sources_attr:
                k = v.get("key") if isinstance(v, dict) else getattr(v, "key", None)
                if not k:
                    continue
                name = v.get("name", k) if isinstance(v, dict) else getattr(v, "name", k)
                kind = v.get("kind", "api") if isinstance(v, dict) else getattr(v, "kind", "api")
                registry_meta[k] = {"name": name, "kind": kind}
    except (ModuleNotFoundError, ImportError):
        pass

    since_7d = iso(utcnow() - timedelta(days=7))
    conn_rows = db.all(
        "SELECT source_key, COUNT(*) AS conns, "
        "SUM(CASE WHEN enabled = 1 THEN 1 ELSE 0 END) AS enabled_conns, "
        "SUM(CASE WHEN status = 'error' OR (last_error IS NOT NULL AND last_error != '') THEN 1 ELSE 0 END) AS errors, "
        "MAX(last_success_at) AS last_success_at "
        "FROM platform_connections GROUP BY source_key"
    )
    conn_map = {r["source_key"]: r for r in conn_rows}

    jobs_rows = db.all("SELECT source, COUNT(*) AS total FROM jobs GROUP BY source")
    jobs_total_map = {r["source"]: int(r["total"]) for r in jobs_rows}
    jobs_7d_rows = db.all("SELECT source, COUNT(*) AS total FROM jobs WHERE created_at >= ? GROUP BY source", [since_7d])
    jobs_7d_map = {r["source"]: int(r["total"]) for r in jobs_7d_rows}

    keys = sorted({*registry_meta.keys(), *conn_map.keys(), *jobs_total_map.keys()})
    items = []
    for k in keys:
        meta = registry_meta.get(k, {"name": k.replace("_", " ").title(), "kind": "unknown"})
        c = conn_map.get(k) or {}
        items.append(
            {
                "key": k,
                "name": meta["name"],
                "kind": meta["kind"],
                "connections": int(c.get("conns") or 0),
                "enabled_connections": int(c.get("enabled_conns") or 0),
                "errors": int(c.get("errors") or 0),
                "jobs_total": jobs_total_map.get(k, 0),
                "jobs_7d": jobs_7d_map.get(k, 0),
                "last_success_at": c.get("last_success_at"),
            }
        )
    return {"items": items}


@router.get("/settings")
def get_settings(_admin: CurrentUser = Depends(require_admin), db: Session = Depends(get_db)):
    return system.get_global_settings(db)


@router.put("/settings")
def put_settings(
    body: AdminSettingsIn,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    patch = body.model_dump(exclude_unset=True)
    updated = system.set_global_settings(db, patch)
    activity.record(
        db,
        user_id=None,
        actor="admin",
        category="admin",
        action="settings_updated",
        message=f"Admin {admin['email']} updated global settings",
        data={"keys": sorted(patch.keys())},
    )
    return updated


def _fallback_fingerprint(company: str, title: str, location: str = "") -> str:
    import hashlib

    norm = lambda s: re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()
    raw = f"{norm(company)}|{norm(title)}|{norm(location)}"
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:24]


@router.post("/maintenance")
def run_maintenance(
    body: MaintenanceIn,
    admin: CurrentUser = Depends(require_admin),
    db: Session = Depends(get_db),
):
    action = (body.action or "").strip()
    result: Dict[str, Any]
    if action == "purge_tasks":
        purged = queue.purge_finished(db, older_than_days=body.older_than_days)
        result = {"purged": purged}
    elif action == "cleanup":
        handled = False
        try:
            from app.services import maintenance as maint_svc  # type: ignore[import-not-found]

            fn = getattr(maint_svc, "cleanup", None)
            if callable(fn):
                res = fn(db)
                result = res if isinstance(res, dict) else {"cleaned": True}
                handled = True
        except (ModuleNotFoundError, ImportError):
            pass
        if not handled:
            now_s = now_iso()
            sessions = db.execute("DELETE FROM auth_sessions WHERE expires_at < ? OR (revoked_at IS NOT NULL AND revoked_at < ?)", [now_s, iso(utcnow() - timedelta(days=7))])
            tokens = db.execute("DELETE FROM user_tokens WHERE expires_at < ? OR used_at IS NOT NULL", [now_s])
            rl = db.execute("DELETE FROM rate_limits WHERE window_end < ?", [now_s])
            locks = db.execute("DELETE FROM locks WHERE expires_at < ?", [now_s])
            recovered = queue.recover_stale(db)
            result = {
                "sessions_deleted": sessions,
                "tokens_deleted": tokens,
                "rate_limits_deleted": rl,
                "locks_deleted": locks,
                "tasks_recovered": recovered,
            }
    elif action == "run_scheduler_tick":
        try:
            from app.workers import scheduler  # type: ignore[import-not-found]

            fn = getattr(scheduler, "tick", None)
            if callable(fn):
                res = fn()
                result = res if isinstance(res, dict) else {"ran": True, "detail": res}
            else:
                result = {"ran": False, "message": "scheduler.tick not found"}
        except (ModuleNotFoundError, ImportError):
            row = queue.enqueue(db, "discovery.tick", {}, priority=20, dedupe_key="discovery.tick")
            result = {"ran": False, "enqueued_task_id": row["id"] if row else None, "message": "Scheduler module not available; enqueued discovery.tick"}
    elif action == "reindex_fingerprints":
        fp_fn = None
        try:
            from app.integrations import normalize as norm_mod  # type: ignore[import-not-found]

            cand = getattr(norm_mod, "fingerprint", None)
            if callable(cand):
                fp_fn = cand
        except (ModuleNotFoundError, ImportError):
            pass
        jobs = db.all("SELECT id, company, title, location, fingerprint FROM jobs")
        updated_count = 0
        for j in jobs:
            if fp_fn is not None:
                new_fp = fp_fn(j.get("company") or "", j.get("title") or "", j.get("location") or "")
            else:
                new_fp = _fallback_fingerprint(j.get("company") or "", j.get("title") or "", j.get("location") or "")
            if new_fp and new_fp != j.get("fingerprint"):
                db.update("jobs", j["id"], {"fingerprint": new_fp})
                updated_count += 1
        result = {"checked": len(jobs), "updated": updated_count}
    else:
        raise AppError(
            "action must be one of: purge_tasks, cleanup, run_scheduler_tick, reindex_fingerprints.",
            code="invalid_action",
        )

    activity.record(
        db,
        user_id=None,
        actor="admin",
        category="admin",
        action=f"maintenance_{action}",
        message=f"Admin {admin['email']} executed maintenance action '{action}'",
        data=result,
    )
    return {"ok": True, "result": result}
