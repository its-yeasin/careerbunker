"""Automation status aggregation and settings validation helpers."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict

from app.core.errors import AppError, Forbidden
from app.db import Session, iso, parse_dt, utcnow
from app.services import notifications, plans, system

VALID_APPLY_MODES = ("off", "manual", "approval", "auto")
HEARTBEAT_KEY = "worker_heartbeat"
WORKER_ALIVE_SECONDS = 120


def is_paused(settings_row: Dict[str, Any]) -> bool:
    pu = parse_dt(settings_row.get("pause_until"))
    return bool(pu and pu > utcnow())


def worker_status(db: Session) -> Dict[str, Any]:
    hb = system.get_setting(db, HEARTBEAT_KEY, None)
    if not isinstance(hb, dict):
        return {"alive": False, "last_heartbeat": None}
    last_at = hb.get("at")
    dt = parse_dt(last_at)
    alive = bool(dt and (utcnow() - dt).total_seconds() <= WORKER_ALIVE_SECONDS)
    return {"alive": alive, "last_heartbeat": last_at}


def applications_today(db: Session, user_id: str) -> int:
    start_of_day = iso(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0))
    return int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? AND submitted_at IS NOT NULL AND submitted_at >= ?",
            [user_id, start_of_day],
        )
        or 0
    )


def status(db: Session, user_id: str) -> Dict[str, Any]:
    """Return automation status matching docs/API.md."""
    s = notifications.get_automation_settings(db, user_id)
    paused = is_paused(s)
    queue_pending = int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? AND status = 'pending_approval'",
            [user_id],
        )
        or 0
    )
    tasks_queued = int(
        db.scalar(
            "SELECT COUNT(*) FROM tasks WHERE user_id = ? AND status IN ('queued', 'running')",
            [user_id],
        )
        or 0
    )
    return {
        "paused": paused,
        "pause_until": s.get("pause_until") if paused else None,
        "discovery_enabled": bool(s.get("discovery_enabled", True)),
        "apply_mode": s.get("apply_mode") or "approval",
        "next_discovery_at": s.get("next_discovery_at"),
        "last_discovery_at": s.get("last_discovery_at"),
        "queue_pending": queue_pending,
        "tasks_queued": tasks_queued,
        "applications_today": applications_today(db, user_id),
        "daily_cap": int(s.get("daily_application_cap") or 10),
        "worker": worker_status(db),
    }


def validate_settings_patch(
    db: Session,
    user: Dict[str, Any],
    current: Dict[str, Any],
    patch: Dict[str, Any],
) -> Dict[str, Any]:
    """Validate and normalize user automation settings updates."""
    out: Dict[str, Any] = {}
    global_cfg = system.get_global_settings(db)
    ack = bool(patch.get("acknowledge_auto_apply", False))

    if "apply_mode" in patch and patch["apply_mode"] is not None:
        mode = str(patch["apply_mode"]).strip().lower()
        if mode not in VALID_APPLY_MODES:
            raise AppError(f"apply_mode must be one of {', '.join(VALID_APPLY_MODES)}.", code="validation_error", status_code=422)
        if mode == "auto":
            if not global_cfg.get("global_auto_apply_enabled", True):
                raise Forbidden("Auto-apply is currently disabled platform-wide by the administrator.", code="auto_apply_disabled")
            if current.get("apply_mode") != "auto" and not ack:
                raise AppError(
                    "Turning on auto-apply requires acknowledging automated submissions (set acknowledge_auto_apply: true).",
                    code="acknowledgement_required",
                    status_code=400,
                )
        out["apply_mode"] = mode

    if "discovery_interval_minutes" in patch and patch["discovery_interval_minutes"] is not None:
        mins = int(patch["discovery_interval_minutes"])
        plan_min = plans.limit(user, "min_discovery_interval_minutes")
        global_min = int(global_cfg.get("discovery_min_interval_minutes", 15))
        effective_min = max(plan_min, global_min) if user.get("role") != "admin" else max(5, min(plan_min, global_min))
        if mins < effective_min:
            raise AppError(
                f"Your plan requires a discovery interval of at least {effective_min} minutes.",
                code="plan_limit",
                status_code=422,
                details={"min_interval_minutes": effective_min},
            )
        if mins > 10080:
            raise AppError("discovery_interval_minutes cannot exceed 10080 (7 days).", code="validation_error", status_code=422)
        out["discovery_interval_minutes"] = mins

    if "daily_application_cap" in patch and patch["daily_application_cap"] is not None:
        cap = int(patch["daily_application_cap"])
        max_cap = plans.limit(user, "applications_per_day")
        if cap < 0:
            raise AppError("daily_application_cap must be 0 or greater.", code="validation_error", status_code=422)
        if cap > max_cap:
            raise AppError(
                f"Your plan allows at most {max_cap} applications per day.",
                code="plan_limit",
                status_code=422,
                details={"max_daily_cap": max_cap},
            )
        out["daily_application_cap"] = cap

    for threshold in ("auto_queue_min_score", "auto_apply_min_score", "notify_min_match_score"):
        if threshold in patch and patch[threshold] is not None:
            val = int(patch[threshold])
            if val < 0 or val > 100:
                raise AppError(f"{threshold} must be between 0 and 100.", code="validation_error", status_code=422)
            out[threshold] = val

    if "digest_hour" in patch and patch["digest_hour"] is not None:
        hr = int(patch["digest_hour"])
        if hr < 0 or hr > 23:
            raise AppError("digest_hour must be between 0 and 23.", code="validation_error", status_code=422)
        out["digest_hour"] = hr

    for qh in ("quiet_hours_start", "quiet_hours_end"):
        if qh in patch:
            val = patch[qh]
            if val is None or val == "":
                out[qh] = None
            else:
                iv = int(val)
                if iv < 0 or iv > 23:
                    raise AppError(f"{qh} must be between 0 and 23.", code="validation_error", status_code=422)
                out[qh] = iv

    if "notify_webhook_url" in patch and patch["notify_webhook_url"] is not None:
        wh = str(patch["notify_webhook_url"]).strip()
        if wh and not wh.startswith(("http://", "https://")):
            raise AppError("notify_webhook_url must start with http:// or https://.", code="validation_error", status_code=422)
        out["notify_webhook_url"] = wh[:1000]

    for bfield in (
        "discovery_enabled",
        "matching_enabled",
        "use_ai_matching",
        "auto_generate_cover_letters",
        "require_cover_letter_review",
        "notify_in_app",
        "notify_email",
        "daily_digest",
    ):
        if bfield in patch and patch[bfield] is not None:
            out[bfield] = bool(patch[bfield])

    return out
