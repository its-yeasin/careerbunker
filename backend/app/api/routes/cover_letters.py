"""Cover letters CRUD, generation, approval, and export routes."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFound
from app.db import Session, get_db
from app.services import activity, cover_letters as cl_svc, profile as profile_svc, resume_render, resumes as resumes_svc

router = APIRouter(prefix="/cover-letters", tags=["cover-letters"])


def _safe_filename(title: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "").strip()).strip("._-")
    return (cleaned or "cover-letter")[:80]


def _enrich_list(db: Session, rows: list[Dict[str, Any]]) -> list[Dict[str, Any]]:
    job_ids = list({r["job_id"] for r in rows if r.get("job_id")})
    jobs_by_id: Dict[str, Dict[str, Any]] = {}
    if job_ids:
        placeholders = ", ".join("?" for _ in job_ids)
        for j in db.all(f"SELECT id, title, company FROM jobs WHERE id IN ({placeholders})", job_ids):
            jobs_by_id[j["id"]] = j
    items = []
    for r in rows:
        job = jobs_by_id.get(r.get("job_id") or "")
        body = str(r.get("body") or "").strip()
        items.append(
            {
                "id": r["id"],
                "title": r["title"],
                "job_id": r.get("job_id"),
                "resume_id": r.get("resume_id"),
                "tone": r.get("tone") or "professional",
                "generated_by": r.get("generated_by") or "manual",
                "is_template": bool(r.get("is_template")),
                "status": r.get("status") or "draft",
                "updated_at": r.get("updated_at"),
                "company": job["company"] if job else None,
                "role_title": job["title"] if job else None,
                "excerpt": body[:200],
            }
        )
    return items


class CoverLetterCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    body: str = Field("", max_length=20000)
    job_id: Optional[str] = None
    resume_id: Optional[str] = None
    tone: str = "professional"
    is_template: bool = False


class CoverLetterUpdateIn(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=150)
    body: Optional[str] = Field(None, max_length=20000)
    job_id: Optional[str] = None
    resume_id: Optional[str] = None
    tone: Optional[str] = None
    is_template: Optional[bool] = None
    status: Optional[str] = None


class GenerateIn(BaseModel):
    job_id: str = Field(..., min_length=1)
    resume_id: Optional[str] = None
    tone: str = "professional"
    length: str = "medium"
    template_id: Optional[str] = None
    extra_context: str = Field("", max_length=1000)


# ── Static routes MUST precede /{letter_id} routes ──────────────────────────
@router.get("")
def list_cover_letters(
    job_id: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    where: Dict[str, Any] = {"user_id": user["id"]}
    if job_id:
        where["job_id"] = job_id
    if status:
        where["status"] = status
    rows = db.find("cover_letters", where, order_by="updated_at DESC")
    return {"items": _enrich_list(db, rows)}


@router.post("/generate", status_code=201)
def generate_cover_letter(
    body: GenerateIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    job_row = resumes_svc.resolve_job(db, user["id"], body.job_id)
    if not job_row:
        raise NotFound("Job not found.")
    resume_row = None
    if body.resume_id:
        resume_row = db.get("resumes", body.resume_id, user_id=user["id"])
        if not resume_row:
            raise NotFound("Resume not found.")
    template_body = None
    if body.template_id:
        tpl = db.get("cover_letters", body.template_id, user_id=user["id"])
        if not tpl:
            raise NotFound("Cover letter template not found.")
        template_body = tpl.get("body") or ""

    return cl_svc.generate(
        db,
        user,
        job_row,
        resume_row=resume_row,
        tone=body.tone,
        length=body.length,
        template_body=template_body,
        extra_context=body.extra_context,
    )


@router.post("", status_code=201)
def create_cover_letter(
    body: CoverLetterCreateIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if body.resume_id and not db.get("resumes", body.resume_id, user_id=user["id"]):
        raise NotFound("Resume not found.")
    resolved_job_id = None
    if body.job_id:
        job_row = resumes_svc.resolve_job(db, user["id"], body.job_id)
        if not job_row:
            raise NotFound("Job not found.")
        resolved_job_id = job_row["id"]

    tone = body.tone.strip().lower()
    if tone not in cl_svc.TONES:
        tone = "professional"

    row = db.insert(
        "cover_letters",
        {
            "user_id": user["id"],
            "title": body.title.strip(),
            "body": body.body,
            "job_id": resolved_job_id,
            "resume_id": body.resume_id,
            "tone": tone,
            "generated_by": "manual",
            "is_template": bool(body.is_template),
            "status": "draft",
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="cover_letter_created",
        message=f"Created cover letter '{row['title']}'",
        entity_type="cover_letter",
        entity_id=row["id"],
    )
    return row


# ── Dynamic /{letter_id} routes ─────────────────────────────────────────────
@router.get("/{letter_id}")
def get_cover_letter(letter_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get("cover_letters", letter_id, user_id=user["id"])
    if not row:
        raise NotFound("Cover letter not found.")
    job = db.get("jobs", row["job_id"]) if row.get("job_id") else None
    return {
        **row,
        "company": job["company"] if job else None,
        "role_title": job["title"] if job else None,
    }


@router.put("/{letter_id}")
def update_cover_letter(
    letter_id: str,
    body: CoverLetterUpdateIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("cover_letters", letter_id, user_id=user["id"])
    if not existing:
        raise NotFound("Cover letter not found.")
    updates = body.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is not None:
        updates["title"] = updates["title"].strip()
    if "tone" in updates and updates["tone"] is not None:
        t = updates["tone"].strip().lower()
        if t not in cl_svc.TONES:
            raise AppError(f"Invalid tone '{updates['tone']}'.", code="invalid_tone")
        updates["tone"] = t
    if "status" in updates and updates["status"] is not None:
        st = updates["status"].strip().lower()
        if st not in ("draft", "approved"):
            raise AppError("status must be 'draft' or 'approved'.", code="invalid_status")
        updates["status"] = st
    if "resume_id" in updates and updates["resume_id"]:
        if not db.get("resumes", updates["resume_id"], user_id=user["id"]):
            raise NotFound("Resume not found.")
    if "job_id" in updates and updates["job_id"]:
        job_row = resumes_svc.resolve_job(db, user["id"], updates["job_id"])
        if not job_row:
            raise NotFound("Job not found.")
        updates["job_id"] = job_row["id"]

    row = db.update("cover_letters", letter_id, updates, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="cover_letter_updated",
        message=f"Updated cover letter '{row['title']}'",
        entity_type="cover_letter",
        entity_id=letter_id,
    )
    return row


@router.delete("/{letter_id}")
def delete_cover_letter(letter_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("cover_letters", letter_id, user_id=user["id"]):
        raise NotFound("Cover letter not found.")
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="cover_letter_deleted",
        message="Deleted cover letter",
        entity_type="cover_letter",
        entity_id=letter_id,
    )
    return {"ok": True}


@router.post("/{letter_id}/approve")
def approve_cover_letter(letter_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.get("cover_letters", letter_id, user_id=user["id"])
    if not existing:
        raise NotFound("Cover letter not found.")
    row = db.update("cover_letters", letter_id, {"status": "approved"}, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="cover_letter_approved",
        message=f"Approved cover letter '{row['title']}'",
        entity_type="cover_letter",
        entity_id=letter_id,
    )
    return row


@router.get("/{letter_id}/export")
def export_cover_letter(
    letter_id: str,
    format: str = Query("pdf"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("cover_letters", letter_id, user_id=user["id"])
    if not existing:
        raise NotFound("Cover letter not found.")
    prof = profile_svc.get_profile_row(db, user["id"])
    sender = {
        "name": prof.get("full_name") or user.get("full_name") or "",
        "email": prof.get("email") or user.get("email") or "",
        "phone": prof.get("phone") or "",
        "location": prof.get("location") or "",
        "linkedin": prof.get("linkedin_url") or "",
    }
    data, content_type, ext = resume_render.render_letter(
        existing.get("title") or "Cover Letter",
        existing.get("body") or "",
        sender_block=sender,
        fmt=format,
    )
    fname = f"{_safe_filename(existing.get('title') or 'cover-letter')}.{ext}"
    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
