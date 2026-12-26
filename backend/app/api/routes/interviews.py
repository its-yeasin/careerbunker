"""Interviews, RFC 5545 calendar export (.ics), and job offers endpoints."""
from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFound
from app.db import Session, get_db, now_iso, parse_dt, utcnow
from app.services import activity, applications as app_svc

# No prefix: serves both /interviews and /offers under /api.
router = APIRouter(tags=["interviews"])

INTERVIEW_TYPES = ("phone", "video", "onsite", "technical", "take_home", "panel", "hr")
INTERVIEW_OUTCOMES = ("pending", "passed", "failed", "cancelled", "rescheduled")
OFFER_STATUSES = ("received", "negotiating", "accepted", "declined", "expired")


class CreateInterviewIn(BaseModel):
    application_id: str
    round_name: str = Field("Interview", max_length=200)
    interview_type: str = "video"
    scheduled_at: Optional[str] = None
    duration_minutes: int = Field(60, ge=5, le=720)
    location: str = Field("", max_length=500)
    interviewers: str = Field("", max_length=500)
    preparation_notes: str = Field("", max_length=10000)
    feedback: str = Field("", max_length=10000)
    outcome: str = "pending"


class UpdateInterviewIn(BaseModel):
    round_name: Optional[str] = Field(None, max_length=200)
    interview_type: Optional[str] = None
    scheduled_at: Optional[str] = None
    duration_minutes: Optional[int] = Field(None, ge=5, le=720)
    location: Optional[str] = Field(None, max_length=500)
    interviewers: Optional[str] = Field(None, max_length=500)
    preparation_notes: Optional[str] = Field(None, max_length=10000)
    feedback: Optional[str] = Field(None, max_length=10000)
    outcome: Optional[str] = None


class CreateOfferIn(BaseModel):
    application_id: str
    base_salary: Optional[int] = Field(None, ge=0)
    currency: str = Field("USD", max_length=10)
    salary_period: str = Field("year", max_length=20)
    bonus: str = Field("", max_length=200)
    equity: str = Field("", max_length=200)
    benefits: str = Field("", max_length=4000)
    start_date: Optional[str] = None
    decision_deadline: Optional[str] = None
    status: str = "received"
    notes: str = Field("", max_length=10000)


class UpdateOfferIn(BaseModel):
    base_salary: Optional[int] = Field(None, ge=0)
    currency: Optional[str] = Field(None, max_length=10)
    salary_period: Optional[str] = Field(None, max_length=20)
    bonus: Optional[str] = Field(None, max_length=200)
    equity: Optional[str] = Field(None, max_length=200)
    benefits: Optional[str] = Field(None, max_length=4000)
    start_date: Optional[str] = None
    decision_deadline: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = Field(None, max_length=10000)


def _app_summary(db: Session, user_id: str, app_id: str) -> Optional[Dict[str, Any]]:
    row = db.get("applications", app_id, user_id=user_id)
    if not row:
        return None
    return {
        "id": row["id"],
        "company": row.get("company") or "",
        "role_title": row.get("role_title") or "",
        "status": row.get("status") or "",
    }


def _ics_escape(value: str) -> str:
    return (
        (value or "")
        .replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
        .replace("\r", "\\n")
    )


def _ics_fold(line: str) -> str:
    encoded = line.encode("utf-8")
    if len(encoded) <= 75:
        return line
    chunks: List[str] = []
    cur = ""
    for ch in line:
        cand = cur + ch
        if len(cand.encode("utf-8")) > (75 if not chunks else 74):
            chunks.append(cur)
            cur = ch
        else:
            cur = cand
    if cur:
        chunks.append(cur)
    return "\r\n ".join(chunks)


def _ics_dt(dt) -> str:
    return dt.strftime("%Y%m%dT%H%M%SZ")


# ── Interviews ──────────────────────────────────────────────────────────────
@router.get("/interviews")
def list_interviews(
    upcoming: Optional[bool] = Query(None),
    application_id: Optional[str] = Query(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    clauses = ["user_id = ?"]
    params: List[Any] = [uid]
    if application_id:
        clauses.append("application_id = ?")
        params.append(application_id)
    now_s = now_iso()
    if upcoming is True:
        clauses.append("scheduled_at IS NOT NULL AND scheduled_at >= ? AND outcome = 'pending'")
        params.append(now_s)
        order = "scheduled_at ASC"
    elif upcoming is False:
        clauses.append("(scheduled_at < ? OR outcome != 'pending')")
        params.append(now_s)
        order = "scheduled_at DESC"
    else:
        order = "COALESCE(scheduled_at, created_at) ASC"
    rows = db.all(f"SELECT * FROM interviews WHERE {' AND '.join(clauses)} ORDER BY {order}", params)
    items = []
    for r in rows:
        item = dict(r)
        item["application"] = _app_summary(db, uid, r["application_id"])
        items.append(item)
    return {"items": items}


@router.post("/interviews", status_code=201)
def create_interview(
    body: CreateInterviewIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    if body.interview_type not in INTERVIEW_TYPES:
        raise AppError(f"Invalid interview_type '{body.interview_type}'.", code="invalid_type")
    if body.outcome not in INTERVIEW_OUTCOMES:
        raise AppError(f"Invalid outcome '{body.outcome}'.", code="invalid_outcome")
    app_row = db.get("applications", body.application_id, user_id=uid)
    if not app_row:
        raise NotFound("Application not found.")

    row = db.insert(
        "interviews",
        {
            "user_id": uid,
            "application_id": app_row["id"],
            "round_name": body.round_name.strip() or "Interview",
            "interview_type": body.interview_type,
            "scheduled_at": body.scheduled_at,
            "duration_minutes": body.duration_minutes,
            "location": body.location.strip(),
            "interviewers": body.interviewers.strip(),
            "preparation_notes": body.preparation_notes,
            "feedback": body.feedback,
            "outcome": body.outcome,
        },
    )
    assert row is not None

    if app_row.get("status") in app_svc.EARLIER_THAN_INTERVIEW:
        app_row = app_svc.transition(
            db,
            uid,
            app_row,
            "interviewing",
            actor="user",
            message=f"Interview scheduled: {row['round_name']}",
        )
    db.insert(
        "application_events",
        {
            "user_id": uid,
            "application_id": app_row["id"],
            "event_type": "interview",
            "message": f"Scheduled {row['round_name']} ({row['interview_type']})" + (f" for {row['scheduled_at']}" if row.get("scheduled_at") else ""),
            "actor": "user",
            "data": {"interview_id": row["id"]},
        },
    )
    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="application",
        action="interview_created",
        message=f"Scheduled {row['round_name']} at {app_row.get('company') or 'employer'}",
        entity_type="interview",
        entity_id=row["id"],
    )
    item = dict(row)
    item["application"] = _app_summary(db, uid, app_row["id"])
    return item


@router.put("/interviews/{interview_id}")
def update_interview(
    interview_id: str,
    body: UpdateInterviewIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    existing = db.get("interviews", interview_id, user_id=uid)
    if not existing:
        raise NotFound("Interview not found.")
    data = body.model_dump(exclude_unset=True)
    if "interview_type" in data and data["interview_type"] not in INTERVIEW_TYPES:
        raise AppError(f"Invalid interview_type '{data['interview_type']}'.", code="invalid_type")
    if "outcome" in data and data["outcome"] not in INTERVIEW_OUTCOMES:
        raise AppError(f"Invalid outcome '{data['outcome']}'.", code="invalid_outcome")
    if "scheduled_at" in data and data["scheduled_at"] != existing.get("scheduled_at"):
        data["reminder_sent_at"] = None
    updated = db.update("interviews", interview_id, data, user_id=uid) or existing
    item = dict(updated)
    item["application"] = _app_summary(db, uid, updated["application_id"])
    return item


@router.delete("/interviews/{interview_id}")
def delete_interview(interview_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("interviews", interview_id, user_id=user["id"]):
        raise NotFound("Interview not found.")
    return {"ok": True}


@router.get("/interviews/{interview_id}/ics")
def export_interview_ics(interview_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    iv = db.get("interviews", interview_id, user_id=uid)
    if not iv:
        raise NotFound("Interview not found.")
    app_row = db.get("applications", iv["application_id"], user_id=uid)
    company = (app_row.get("company") or "Employer") if app_row else "Employer"
    role = (app_row.get("role_title") or "Role") if app_row else "Role"

    start = parse_dt(iv.get("scheduled_at")) or utcnow()
    duration = int(iv.get("duration_minutes") or 60)
    end = start + timedelta(minutes=duration)

    summary = f"{iv.get('round_name') or 'Interview'} — {role} at {company}"
    desc_parts = [f"Role: {role}", f"Company: {company}", f"Type: {iv.get('interview_type') or 'video'}"]
    if iv.get("interviewers"):
        desc_parts.append(f"Interviewers: {iv['interviewers']}")
    if iv.get("preparation_notes"):
        desc_parts.append(f"Notes: {iv['preparation_notes']}")

    raw_lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//CareerBunker//Interviews//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        "BEGIN:VEVENT",
        f"UID:{iv['id']}@careerbunker",
        f"DTSTAMP:{_ics_dt(utcnow())}",
        f"DTSTART:{_ics_dt(start)}",
        f"DTEND:{_ics_dt(end)}",
        f"SUMMARY:{_ics_escape(summary)}",
        f"DESCRIPTION:{_ics_escape(chr(10).join(desc_parts))}",
    ]
    if iv.get("location"):
        raw_lines.append(f"LOCATION:{_ics_escape(iv['location'])}")
    raw_lines.extend(["END:VEVENT", "END:VCALENDAR"])
    ics = "\r\n".join(_ics_fold(line) for line in raw_lines) + "\r\n"

    return Response(
        content=ics,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="interview-{iv["id"][:8]}.ics"'},
    )


# ── Offers ──────────────────────────────────────────────────────────────────
@router.get("/offers")
def list_offers(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    rows = db.find("offers", {"user_id": uid}, order_by="created_at DESC")
    items = []
    for r in rows:
        item = dict(r)
        item["application"] = _app_summary(db, uid, r["application_id"])
        items.append(item)
    return {"items": items}


@router.post("/offers", status_code=201)
def create_offer(
    body: CreateOfferIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    if body.status not in OFFER_STATUSES:
        raise AppError(f"Invalid offer status '{body.status}'.", code="invalid_status")
    app_row = db.get("applications", body.application_id, user_id=uid)
    if not app_row:
        raise NotFound("Application not found.")

    row = db.insert(
        "offers",
        {
            "user_id": uid,
            "application_id": app_row["id"],
            "base_salary": body.base_salary,
            "currency": body.currency,
            "salary_period": body.salary_period,
            "bonus": body.bonus,
            "equity": body.equity,
            "benefits": body.benefits,
            "start_date": body.start_date,
            "decision_deadline": body.decision_deadline,
            "status": body.status,
            "notes": body.notes,
        },
    )
    assert row is not None

    if app_row.get("status") not in ("offer", "accepted", "rejected", "withdrawn"):
        app_row = app_svc.transition(
            db,
            uid,
            app_row,
            "offer",
            actor="user",
            message=f"Offer recorded ({row.get('currency') or 'USD'} {row.get('base_salary') or ''}).",
        )
    db.insert(
        "application_events",
        {
            "user_id": uid,
            "application_id": app_row["id"],
            "event_type": "offer",
            "message": f"Offer received ({row['status']})",
            "actor": "user",
            "data": {"offer_id": row["id"]},
        },
    )
    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="application",
        action="offer_created",
        message=f"Offer logged for {app_row.get('role_title') or ''} at {app_row.get('company') or ''}",
        entity_type="offer",
        entity_id=row["id"],
    )
    item = dict(row)
    item["application"] = _app_summary(db, uid, app_row["id"])
    return item


@router.put("/offers/{offer_id}")
def update_offer(
    offer_id: str,
    body: UpdateOfferIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    uid = user["id"]
    existing = db.get("offers", offer_id, user_id=uid)
    if not existing:
        raise NotFound("Offer not found.")
    data = body.model_dump(exclude_unset=True)
    if "status" in data and data["status"] not in OFFER_STATUSES:
        raise AppError(f"Invalid offer status '{data['status']}'.", code="invalid_status")
    updated = db.update("offers", offer_id, data, user_id=uid) or existing
    if data.get("status") == "accepted":
        app_row = db.get("applications", updated["application_id"], user_id=uid)
        if app_row and app_row.get("status") in ("submitted", "interviewing", "offer"):
            app_svc.transition(db, uid, app_row, "accepted", actor="user", message="Offer accepted.")
    item = dict(updated)
    item["application"] = _app_summary(db, uid, updated["application_id"])
    return item


@router.delete("/offers/{offer_id}")
def delete_offer(offer_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("offers", offer_id, user_id=user["id"]):
        raise NotFound("Offer not found.")
    return {"ok": True}
