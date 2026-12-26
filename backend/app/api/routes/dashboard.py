"""Command Center dashboard overview endpoint."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List

from fastapi import APIRouter, Depends

from app.api.deps import CurrentUser, get_current_user
from app.db import Session, get_db, iso, now_iso, parse_dt, utcnow
from app.services import notifications as notif_svc, plans, profile as profile_svc, system

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

_DASHBOARD_PIPELINE = [
    ("submitted", "Submitted"),
    ("interviewing", "Interviewing"),
    ("offer", "Offer"),
    ("accepted", "Accepted"),
    ("rejected", "Rejected"),
    ("withdrawn", "Withdrawn"),
]


def _trend_14d(db: Session, sql: str, params: List[Any]) -> List[Dict[str, Any]]:
    now = utcnow()
    days = [(now - timedelta(days=offset)).strftime("%Y-%m-%d") for offset in range(13, -1, -1)]
    counts = {d: 0 for d in days}
    since = f"{days[0]}T00:00:00Z"
    for row in db.all(sql, [*params, since]):
        ts = row.get("ts") or ""
        day = str(ts)[:10]
        if day in counts:
            counts[day] += 1
    return [{"date": d, "count": counts[d]} for d in days]


def _serialize_top_match(db: Session, uj: Dict[str, Any]) -> Dict[str, Any]:
    job = db.get("jobs", uj["job_id"])
    app_row = db.find_one("applications", {"user_id": uj["user_id"], "job_id": uj["job_id"]}, order_by="created_at DESC")
    app_id = app_row["id"] if app_row else None
    if job:
        try:
            from app.services import jobs as jobs_svc  # type: ignore[import-not-found]

            fn = getattr(jobs_svc, "serialize_user_job", None)
            if callable(fn):
                return fn(uj, job, detail=False, application_id=app_id)
        except (ModuleNotFoundError, ImportError):
            pass
    desc = (job.get("description") or "") if job else ""
    if len(desc) > 400:
        desc = desc[:400]
    return {
        "id": uj["id"],
        "job_id": uj["job_id"],
        "status": uj.get("status") or "new",
        "match_score": uj.get("match_score") or 0,
        "match_breakdown": uj.get("match_breakdown") or {},
        "match_reasons": uj.get("match_reasons") or [],
        "match_gaps": uj.get("match_gaps") or [],
        "match_engine": uj.get("match_engine") or "local",
        "match_summary": uj.get("match_summary") or "",
        "priority": uj.get("priority") or "normal",
        "labels": uj.get("labels") or [],
        "category": uj.get("category"),
        "notes": uj.get("notes"),
        "saved_at": uj.get("saved_at"),
        "created_at": uj.get("created_at"),
        "discovered_via": uj.get("discovered_via"),
        "application_id": app_id,
        "job": (
            {
                "id": job["id"],
                "source": job.get("source") or "",
                "source_name": job.get("source") or "",
                "url": job.get("url") or "",
                "apply_url": job.get("apply_url") or job.get("url") or "",
                "apply_method": job.get("apply_method") or "external",
                "title": job.get("title") or "",
                "company": job.get("company") or "",
                "company_logo": job.get("company_logo"),
                "location": job.get("location") or "",
                "remote_type": job.get("remote_type") or "unknown",
                "employment_type": job.get("employment_type"),
                "seniority": job.get("seniority"),
                "salary_min": job.get("salary_min"),
                "salary_max": job.get("salary_max"),
                "salary_currency": job.get("salary_currency"),
                "tags": job.get("tags") or [],
                "posted_at": job.get("posted_at"),
                "description": desc,
            }
            if job
            else None
        ),
    }


def _worker_status(db: Session) -> Dict[str, Any]:
    hb = system.get_setting(db, "worker_heartbeat", None)
    last_hb = hb.get("at") if isinstance(hb, dict) else None
    alive = False
    if last_hb:
        dt = parse_dt(last_hb)
        if dt and (utcnow() - dt).total_seconds() <= 120:
            alive = True
    return {"alive": alive, "last_heartbeat": last_hb}


def _automation_status(db: Session, user: Dict[str, Any]) -> Dict[str, Any]:
    try:
        from app.services import automation as auto_svc  # type: ignore[import-not-found]

        fn = getattr(auto_svc, "status", None)
        if callable(fn):
            return fn(db, user["id"])
    except (ModuleNotFoundError, ImportError):
        pass

    uid = user["id"]
    prefs = notif_svc.get_automation_settings(db, uid)
    pause_until = prefs.get("pause_until")
    paused = bool(pause_until and pause_until > now_iso())
    queue_pending = int(
        db.scalar("SELECT COUNT(*) FROM applications WHERE user_id = ? AND status = 'pending_approval'", [uid]) or 0
    )
    tasks_queued = int(
        db.scalar("SELECT COUNT(*) FROM tasks WHERE user_id = ? AND status = 'queued'", [uid]) or 0
    )
    today_start = utcnow().strftime("%Y-%m-%dT00:00:00Z")
    apps_today = int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? AND submitted_at IS NOT NULL AND submitted_at >= ?",
            [uid, today_start],
        )
        or 0
    )
    daily_cap = min(int(prefs.get("daily_application_cap") or 0), plans.limit(user, "applications_per_day"))
    return {
        "paused": paused,
        "pause_until": pause_until,
        "discovery_enabled": bool(prefs.get("discovery_enabled", True)),
        "apply_mode": prefs.get("apply_mode") or "approval",
        "next_discovery_at": prefs.get("next_discovery_at"),
        "last_discovery_at": prefs.get("last_discovery_at"),
        "queue_pending": queue_pending,
        "tasks_queued": tasks_queued,
        "applications_today": apps_today,
        "daily_cap": daily_cap,
        "worker": _worker_status(db),
    }


@router.get("/overview")
def overview(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    now = utcnow()
    now_s = iso(now)
    today_start = now.strftime("%Y-%m-%dT00:00:00Z")
    since_30d = iso(now - timedelta(days=30))

    prefs = db.find_one("job_preferences", {"user_id": uid}) or {}
    min_score = int(prefs.get("min_match_score") if prefs.get("min_match_score") is not None else 55)

    jobs_discovered = db.count("user_jobs", {"user_id": uid})
    new_today = int(
        db.scalar("SELECT COUNT(*) FROM user_jobs WHERE user_id = ? AND created_at >= ?", [uid, today_start]) or 0
    )
    recommended = int(
        db.scalar(
            "SELECT COUNT(*) FROM user_jobs WHERE user_id = ? AND status IN ('new', 'viewed') AND match_score >= ?",
            [uid, min_score],
        )
        or 0
    )
    saved = int(
        db.scalar("SELECT COUNT(*) FROM user_jobs WHERE user_id = ? AND status IN ('saved', 'shortlisted')", [uid]) or 0
    )

    pending_approval = db.count("applications", {"user_id": uid, "status": "pending_approval"})
    applications_total = db.count("applications", {"user_id": uid})
    submitted_30d = int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? AND submitted_at IS NOT NULL AND submitted_at >= ?",
            [uid, since_30d],
        )
        or 0
    )
    interviews_upcoming = int(
        db.scalar(
            "SELECT COUNT(*) FROM interviews WHERE user_id = ? AND outcome = 'pending' AND scheduled_at IS NOT NULL AND scheduled_at >= ?",
            [uid, now_s],
        )
        or 0
    )
    offers_count = db.count("offers", {"user_id": uid})

    status_counts = {
        r["status"]: int(r["n"])
        for r in db.all("SELECT status, COUNT(*) AS n FROM applications WHERE user_id = ? GROUP BY status", [uid])
    }
    submitted_ever = int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? "
            "AND (submitted_at IS NOT NULL OR status IN ('submitted', 'interviewing', 'offer', 'accepted', 'rejected'))",
            [uid],
        )
        or 0
    )
    responded = sum(status_counts.get(s, 0) for s in ("interviewing", "offer", "accepted", "rejected"))
    response_rate = round((100.0 * responded / submitted_ever), 1) if submitted_ever > 0 else 0.0

    pipeline = [
        {"status": s, "label": label, "count": status_counts.get(s, 0)}
        for s, label in _DASHBOARD_PIPELINE
    ]

    top_rows = db.all(
        "SELECT * FROM user_jobs WHERE user_id = ? AND status NOT IN ('dismissed', 'archived') "
        "ORDER BY match_score DESC, created_at DESC LIMIT 5",
        [uid],
    )
    top_matches = [_serialize_top_match(db, uj) for uj in top_rows]

    iv_rows = db.all(
        "SELECT * FROM interviews WHERE user_id = ? AND outcome = 'pending' AND scheduled_at IS NOT NULL AND scheduled_at >= ? "
        "ORDER BY scheduled_at ASC LIMIT 5",
        [uid, now_s],
    )
    upcoming_interviews: List[Dict[str, Any]] = []
    for iv in iv_rows:
        app_row = db.get("applications", iv["application_id"], user_id=uid)
        item = dict(iv)
        item["application"] = (
            {
                "id": app_row["id"],
                "company": app_row.get("company") or "",
                "role_title": app_row.get("role_title") or "",
                "status": app_row.get("status") or "",
            }
            if app_row
            else None
        )
        upcoming_interviews.append(item)

    recent_activity = db.find("activity_logs", {"user_id": uid}, order_by="created_at DESC", limit=8)

    discovery_trend = _trend_14d(
        db,
        "SELECT created_at AS ts FROM user_jobs WHERE user_id = ? AND created_at >= ?",
        [uid],
    )
    applications_trend = _trend_14d(
        db,
        "SELECT COALESCE(submitted_at, created_at) AS ts FROM applications WHERE user_id = ? AND COALESCE(submitted_at, created_at) >= ?",
        [uid],
    )

    full_profile = profile_svc.get_full_profile(db, uid)
    prof = full_profile["profile"]
    comp = full_profile["completeness"]
    resumes_count = db.count("resumes", {"user_id": uid})
    verified_answers = int(
        db.scalar("SELECT COUNT(*) FROM answer_entries WHERE user_id = ? AND verified = 1 AND TRIM(answer) != ''", [uid])
        or 0
    )
    enabled_connections = int(
        db.scalar("SELECT COUNT(*) FROM platform_connections WHERE user_id = ? AND enabled = 1", [uid]) or 0
    )
    auto_row = notif_svc.get_automation_settings(db, uid)

    has_imported = bool(prof.get("source") == "resume_import" or full_profile.get("experiences") or resumes_count > 0)
    profile_verified = bool(
        comp.get("unverified_count", 0) == 0
        and all(profile_svc.is_field_verified(prof, f) for f in profile_svc.SUBMISSION_FIELDS)
    )
    has_prefs = bool((prefs.get("target_titles") or []) or (prefs.get("keywords") or []))
    auto_configured = bool(
        auto_row.get("last_discovery_at")
        or (auto_row.get("apply_mode") or "approval") != "approval"
        or (auto_row.get("updated_at") and auto_row.get("created_at") and auto_row["updated_at"] != auto_row["created_at"])
    )

    setup_checklist = [
        {"key": "import_resume", "label": "Import your resume", "done": has_imported, "link": "/onboarding"},
        {"key": "verify_profile", "label": "Verify profile facts", "done": profile_verified, "link": "/app/profile"},
        {"key": "preferences", "label": "Set job preferences", "done": has_prefs, "link": "/app/preferences"},
        {"key": "answers", "label": "Verify application answers", "done": verified_answers > 0, "link": "/app/answers"},
        {"key": "resume", "label": "Create an ATS resume", "done": resumes_count > 0, "link": "/app/resumes"},
        {"key": "connections", "label": "Connect job sources", "done": enabled_connections > 0, "link": "/app/connections"},
        {"key": "automation", "label": "Configure autopilot", "done": auto_configured, "link": "/app/automation"},
    ]

    return {
        "stats": {
            "jobs_discovered": jobs_discovered,
            "new_today": new_today,
            "recommended": recommended,
            "saved": saved,
            "pending_approval": pending_approval,
            "applications_total": applications_total,
            "submitted_30d": submitted_30d,
            "interviews_upcoming": interviews_upcoming,
            "offers": offers_count,
            "response_rate": response_rate,
        },
        "pipeline": pipeline,
        "top_matches": top_matches,
        "upcoming_interviews": upcoming_interviews,
        "recent_activity": recent_activity,
        "discovery_trend": discovery_trend,
        "applications_trend": applications_trend,
        "automation": _automation_status(db, user),
        "profile_completeness": {"score": comp["score"], "missing": comp["missing"]},
        "setup_checklist": setup_checklist,
    }
