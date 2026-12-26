"""Automation settings, status, manual run trigger, pause/resume, and run history routes."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel

from app.api.deps import CurrentUser, Page, get_current_user
from app.core import ratelimit
from app.core.errors import AppError
from app.db import Session, get_db, iso, utcnow
from app.services import activity, automation as auto_svc, notifications, plans, system
from app.workers.queue import enqueue

router = APIRouter(prefix="/automation", tags=["automation"])

INDEFINITE_PAUSE_ISO = "2099-12-31T23:59:59Z"


class AutomationRunIn(BaseModel):
    kind: str


class PauseIn(BaseModel):
    hours: Optional[int] = 24


def _settings_response(db: Session, user: Dict[str, Any], row: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(row)
    global_cfg = system.get_global_settings(db)
    out["plan_limits"] = plans.plan_for(user)["limits"]
    out["global_auto_apply_enabled"] = bool(global_cfg.get("global_auto_apply_enabled", True))
    return out


@router.get("/settings")
def get_settings(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = notifications.get_automation_settings(db, user["id"])
    return _settings_response(db, user, row)


@router.put("/settings")
def update_settings(
    patch: Dict[str, Any],
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    current = notifications.get_automation_settings(db, uid)
    validated = auto_svc.validate_settings_patch(db, user, current, patch or {})
    if validated:
        updated = db.update("automation_settings", current["id"], validated, user_id=uid) or current
        activity.record(
            db,
            user_id=uid,
            actor="user",
            category="automation",
            action="settings_updated",
            message=f"Updated automation settings ({', '.join(sorted(validated.keys()))})",
            data={"fields": sorted(validated.keys()), "apply_mode": updated.get("apply_mode")},
        )
    else:
        updated = current
    return _settings_response(db, user, updated)


@router.get("/status")
def get_status(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return auto_svc.status(db, user["id"])


@router.post("/run")
def run_now(body: AutomationRunIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    kind = (body.kind or "").strip().lower()
    mapping = {
        "discovery": ("discovery.user", {"user_id": uid, "trigger": "manual"}, f"discovery.user:{uid}"),
        "matching": ("matching.user", {"user_id": uid}, f"matching.user:{uid}"),
        "apply": ("apply.auto_queue", {"user_id": uid}, f"apply.auto_queue:{uid}"),
        "digest": ("digest.user", {"user_id": uid}, f"digest.user:{uid}:manual"),
    }
    if kind not in mapping:
        raise AppError("kind must be one of discovery, matching, apply, digest.", code="validation_error", status_code=422)
    ratelimit.enforce(f"automation_run:{uid}:{kind}", 12, 300)
    task_kind, payload, dedupe = mapping[kind]
    row = enqueue(db, task_kind, payload, user_id=uid, priority=20, dedupe_key=dedupe)
    if row is None:
        existing = db.one(
            "SELECT id FROM tasks WHERE dedupe_key = ? AND status IN ('queued', 'running') LIMIT 1",
            [dedupe],
        )
        return {"task_id": existing["id"] if existing else None, "already_queued": True}
    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="automation",
        action=f"manual_run_{kind}",
        message=f"Triggered manual {kind} run",
        data={"task_id": row["id"]},
    )
    return {"task_id": row["id"]}


@router.post("/pause")
def pause_automation(
    body: Optional[PauseIn] = None,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    s = notifications.get_automation_settings(db, uid)
    hours = body.hours if body is not None else 24
    if hours is None:
        pause_until = INDEFINITE_PAUSE_ISO
        msg = "Automation paused indefinitely"
    else:
        if hours < 1 or hours > 8760:
            raise AppError("hours must be between 1 and 8760, or null for indefinite pause.", code="validation_error", status_code=422)
        pause_until = iso(utcnow() + timedelta(hours=hours))
        msg = f"Automation paused for {hours} hour{'s' if hours != 1 else ''}"
    db.update("automation_settings", s["id"], {"pause_until": pause_until}, user_id=uid)
    activity.record(db, user_id=uid, actor="user", category="automation", action="paused", message=msg, data={"pause_until": pause_until})
    return auto_svc.status(db, uid)


@router.post("/resume")
def resume_automation(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    s = notifications.get_automation_settings(db, uid)
    db.update("automation_settings", s["id"], {"pause_until": None}, user_id=uid)
    activity.record(db, user_id=uid, actor="user", category="automation", action="resumed", message="Automation resumed")
    return auto_svc.status(db, uid)


@router.get("/runs")
def list_runs(
    kind: Optional[str] = None,
    status: Optional[str] = None,
    page: Page = Depends(),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    clauses = ["user_id = ?"]
    params: List[Any] = [user["id"]]
    if kind:
        clauses.append("kind = ?")
        params.append(kind.strip().lower())
    if status:
        clauses.append("status = ?")
        params.append(status.strip().lower())
    where_sql = " AND ".join(clauses)
    total = int(db.scalar(f"SELECT COUNT(*) FROM automation_runs WHERE {where_sql}", params) or 0)
    rows = db.all(
        f"SELECT * FROM automation_runs WHERE {where_sql} ORDER BY started_at DESC LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    return page.wrap(rows, total)
