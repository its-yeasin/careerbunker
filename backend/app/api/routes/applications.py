"""Applications queue, Kanban pipeline, verification gate, handoff packet & events."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, Page, get_current_user
from app.core.errors import AppError, Conflict, NotFound
from app.db import Session, get_db, now_iso
from app.services import activity, applications as app_svc, submitters
from app.workers.queue import enqueue

router = APIRouter(prefix="/applications", tags=["applications"])


class CreateApplicationIn(BaseModel):
    user_job_id: Optional[str] = None
    job_id: Optional[str] = None
    resume_id: Optional[str] = None
    cover_letter_id: Optional[str] = None
    mode: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=10000)
    # Manual external application logging fields
    company: Optional[str] = Field(None, max_length=200)
    role_title: Optional[str] = Field(None, max_length=200)
    job_url: Optional[str] = Field(None, max_length=1000)
    status: Optional[str] = None
    submitted_at: Optional[str] = None
    external_ref: Optional[str] = Field(None, max_length=200)
    source: Optional[str] = Field(None, max_length=64)
    salary_expectation: Optional[str] = Field(None, max_length=200)
    submission_method: Optional[str] = None


class PatchApplicationIn(BaseModel):
    status: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=10000)
    resume_id: Optional[str] = None
    cover_letter_id: Optional[str] = None
    answers: Optional[List[Dict[str, Any]]] = None
    priority: Optional[str] = None
    next_action: Optional[str] = Field(None, max_length=500)
    next_action_at: Optional[str] = None
    salary_expectation: Optional[str] = Field(None, max_length=200)
    external_ref: Optional[str] = Field(None, max_length=200)
    submission_method: Optional[str] = None


class MarkSubmittedIn(BaseModel):
    submitted_at: Optional[str] = None
    external_ref: Optional[str] = Field(None, max_length=200)
    notes: Optional[str] = Field(None, max_length=4000)


class CreateEventIn(BaseModel):
    message: str = Field(..., min_length=1, max_length=4000)


def _get_app_or_404(db: Session, user_id: str, app_id: str) -> Dict[str, Any]:
    row = db.get("applications", app_id, user_id=user_id)
    if not row:
        raise NotFound("Application not found.")
    return row


# ── Static routes MUST precede /{app_id} ────────────────────────────────────
@router.get("/queue")
def get_queue(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    placeholders = ", ".join("?" for _ in app_svc.QUEUE_STATUSES)
    rows = db.all(
        f"SELECT * FROM applications WHERE user_id = ? AND status IN ({placeholders}) "
        "ORDER BY CASE status "
        "WHEN 'pending_approval' THEN 0 "
        "WHEN 'needs_manual_action' THEN 1 "
        "WHEN 'failed' THEN 2 "
        "WHEN 'approved' THEN 3 "
        "ELSE 4 END, updated_at DESC",
        [uid, *app_svc.QUEUE_STATUSES],
    )
    counts = {s: 0 for s in app_svc.QUEUE_STATUSES}
    for r in rows:
        st = r.get("status")
        if st in counts:
            counts[st] += 1
    counts["total"] = len(rows)
    return {"items": [app_svc.serialize_application(db, r) for r in rows], "counts": counts}


@router.get("/pipeline")
def get_pipeline(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    statuses = [s for s, _ in app_svc.PIPELINE_COLUMNS]
    placeholders = ", ".join("?" for _ in statuses)
    rows = db.all(
        f"SELECT * FROM applications WHERE user_id = ? AND status IN ({placeholders}) ORDER BY updated_at DESC",
        [uid, *statuses],
    )
    grouped: Dict[str, List[Dict[str, Any]]] = {s: [] for s in statuses}
    for r in rows:
        st = r.get("status")
        if st in grouped:
            grouped[st].append(app_svc.serialize_application(db, r))
    return {
        "columns": [
            {"status": status, "label": label, "items": grouped[status]}
            for status, label in app_svc.PIPELINE_COLUMNS
        ]
    }


@router.get("")
def list_applications(
    status: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    mode: Optional[str] = Query(None),
    sort: str = Query("updated"),
    page: Page = Depends(),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    clauses = ["user_id = ?"]
    params: List[Any] = [uid]
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        if statuses:
            clauses.append(f"status IN ({', '.join('?' for _ in statuses)})")
            params.extend(statuses)
    if mode:
        clauses.append("mode = ?")
        params.append(mode.strip().lower())
    if q and q.strip():
        like = f"%{q.strip()}%"
        clauses.append(f"({db.ilike('company')} OR {db.ilike('role_title')} OR {db.ilike('notes')})")
        params.extend([like, like, like])
    where = " WHERE " + " AND ".join(clauses)
    order_map = {
        "updated": "updated_at DESC",
        "created": "created_at DESC",
        "score": "COALESCE(match_score, -1) DESC, updated_at DESC",
    }
    order = order_map.get(sort, "updated_at DESC")
    total = int(db.scalar(f"SELECT COUNT(*) FROM applications{where}", params) or 0)
    rows = db.all(
        f"SELECT * FROM applications{where} ORDER BY {order} LIMIT ? OFFSET ?",
        [*params, page.limit, page.offset],
    )
    items = [app_svc.serialize_application(db, r) for r in rows]
    return page.wrap(items, total)


@router.post("", status_code=201)
def create_application(
    body: CreateApplicationIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    manual_fields = None
    if not body.user_job_id and not body.job_id and (body.company or body.role_title):
        manual_fields = {
            "company": body.company,
            "role_title": body.role_title,
            "job_url": body.job_url,
            "status": body.status or "submitted",
            "submitted_at": body.submitted_at,
            "external_ref": body.external_ref,
            "source": body.source or "manual",
            "salary_expectation": body.salary_expectation,
            "submission_method": body.submission_method or "handoff",
            "notes": body.notes,
        }
    return app_svc.create_application(
        db,
        user,
        user_job_id=body.user_job_id,
        job_id=body.job_id,
        mode=body.mode,
        trigger="user",
        resume_id=body.resume_id,
        cover_letter_id=body.cover_letter_id,
        notes=body.notes,
        manual_fields=manual_fields,
    )


# ── Item routes ─────────────────────────────────────────────────────────────
@router.get("/{app_id}")
def get_application(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _get_app_or_404(db, user["id"], app_id)
    return app_svc.serialize_application(db, row, detail=True)


@router.patch("/{app_id}")
def patch_application(
    app_id: str,
    body: PatchApplicationIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    data = body.model_dump(exclude_unset=True)
    new_status = data.pop("status", None)

    if "resume_id" in data and data["resume_id"] is not None:
        if not db.get("resumes", data["resume_id"], user_id=uid):
            raise NotFound("Resume not found.")
    if "cover_letter_id" in data and data["cover_letter_id"] is not None:
        if not db.get("cover_letters", data["cover_letter_id"], user_id=uid):
            raise NotFound("Cover letter not found.")
    if "submission_method" in data and data["submission_method"] is not None:
        method = str(data["submission_method"]).strip().lower()
        if method not in submitters.SUPPORTED_METHODS:
            raise AppError(f"Unsupported submission_method '{method}'.", code="invalid_method")
        data["submission_method"] = method
    if "priority" in data and data["priority"] is not None:
        if data["priority"] not in ("low", "normal", "high", "urgent"):
            raise AppError("priority must be low, normal, high, or urgent.", code="invalid_priority")

    recheck_needed = any(k in data for k in ("resume_id", "cover_letter_id", "answers", "submission_method"))
    if data:
        row = db.update("applications", app_id, data, user_id=uid) or row
    if recheck_needed:
        issues = app_svc.verification_issues(db, user, row, for_auto=False)
        row = db.update("applications", app_id, {"verification_issues": issues}, user_id=uid) or row
    if new_status and new_status != row.get("status"):
        extra = {"submitted_at": now_iso()} if new_status == "submitted" and not row.get("submitted_at") else None
        row = app_svc.transition(db, uid, row, new_status, actor="user", extra_updates=extra)
    elif data:
        activity.record(
            db,
            user_id=uid,
            actor="user",
            category="application",
            action="updated",
            message=f"Updated application {row.get('role_title') or ''} at {row.get('company') or ''}",
            entity_type="application",
            entity_id=app_id,
        )
    return app_svc.serialize_application(db, row)


@router.delete("/{app_id}")
def delete_application(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    if not db.delete("applications", app_id, user_id=uid):
        raise NotFound("Application not found.")
    activity.record(db, user_id=uid, actor="user", category="application", action="deleted", message="Application deleted", entity_type="application", entity_id=app_id)
    return {"ok": True}


@router.post("/{app_id}/approve")
def approve_application(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    issues = app_svc.verification_issues(db, user, row, for_auto=False)
    if issues:
        db.update("applications", app_id, {"verification_issues": issues}, user_id=uid)
        raise Conflict(
            "Resolve verification issues before approving this application.",
            code="verification_required",
            details={"issues": issues},
        )
    updated = app_svc.transition(
        db,
        uid,
        row,
        "approved",
        actor="user",
        message="Application approved for submission.",
        extra_updates={"approved_at": now_iso(), "verification_issues": []},
        notify_user=False,
    )
    enqueue(db, "apply.process", {"application_id": app_id}, user_id=uid, priority=10, dedupe_key=f"apply.process:{app_id}")
    return app_svc.serialize_application(db, updated)


@router.post("/{app_id}/reject")
def reject_application(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    updated = app_svc.transition(db, uid, row, "withdrawn", actor="user", message="Application declined by user.", notify_user=False)
    return app_svc.serialize_application(db, updated)


@router.post("/{app_id}/mark-submitted")
def mark_submitted(
    app_id: str,
    body: Optional[MarkSubmittedIn] = Body(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    payload = body or MarkSubmittedIn()
    extra: Dict[str, Any] = {"submitted_at": payload.submitted_at or now_iso(), "last_error": ""}
    if payload.external_ref is not None:
        extra["external_ref"] = payload.external_ref
    if payload.notes:
        existing_notes = (row.get("notes") or "").strip()
        extra["notes"] = f"{existing_notes}\n{payload.notes}".strip() if existing_notes else payload.notes
    updated = app_svc.transition(
        db,
        uid,
        row,
        "submitted",
        actor="user",
        message="Marked as submitted manually.",
        extra_updates=extra,
    )
    return app_svc.serialize_application(db, updated)


@router.post("/{app_id}/recheck")
def recheck_application(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    updated = app_svc.recheck_application(db, user, row)
    return app_svc.serialize_application(db, updated)


@router.post("/{app_id}/events", status_code=201)
def add_event(
    app_id: str,
    body: CreateEventIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    row = _get_app_or_404(db, uid, app_id)
    ev = db.insert(
        "application_events",
        {
            "user_id": uid,
            "application_id": row["id"],
            "event_type": "note",
            "message": body.message.strip(),
            "actor": "user",
            "data": {},
        },
    )
    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="application",
        action="note_added",
        message=body.message.strip()[:200],
        entity_type="application",
        entity_id=app_id,
    )
    return ev


@router.get("/{app_id}/packet")
def get_packet(app_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _get_app_or_404(db, user["id"], app_id)
    return app_svc.build_packet(db, user, row)
