"""Resumes CRUD, profile sync, tailoring, ATS check, and export routes."""
from __future__ import annotations

import re
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.errors import AppError, NotFound
from app.db import Session, get_db
from app.services import activity, profile as profile_svc, resume_render, resumes as resumes_svc

router = APIRouter(prefix="/resumes", tags=["resumes"])


def _safe_filename(title: str, fallback: str = "resume") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", (title or "").strip()).strip("._-")
    return (cleaned or fallback)[:80]


def _check_template(tpl: Optional[str]) -> str:
    val = (tpl or "bunker").strip().lower()
    if val not in resumes_svc.TEMPLATE_KEYS:
        raise AppError(f"Unknown template '{tpl}'. Choose one of {sorted(resumes_svc.TEMPLATE_KEYS)}.", code="invalid_template")
    return val


class ResumeCreateIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=150)
    target_role: str = Field("", max_length=150)
    template: str = "bunker"
    from_profile: bool = True
    content: Optional[Dict[str, Any]] = None


class ResumeUpdateIn(BaseModel):
    title: Optional[str] = Field(None, min_length=1, max_length=150)
    target_role: Optional[str] = Field(None, max_length=150)
    template: Optional[str] = None
    content: Optional[Dict[str, Any]] = None


class TailorIn(BaseModel):
    job_id: str = Field(..., min_length=1)


# ── Static routes MUST precede /{resume_id} routes ──────────────────────────
@router.get("/templates")
def list_templates():
    return {"items": resumes_svc.TEMPLATES}


@router.get("")
def list_resumes(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = db.all(
        "SELECT id, title, target_role, template, is_default, ats_score, job_id, updated_at, created_at "
        "FROM resumes WHERE user_id = ? ORDER BY is_default DESC, updated_at DESC",
        [user["id"]],
    )
    return {"items": rows}


@router.post("", status_code=201)
def create_resume(body: ResumeCreateIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    resumes_svc.check_resume_limit(db, user)
    tpl = _check_template(body.template)
    if body.content is not None:
        content = resumes_svc.normalize_content(body.content)
    elif body.from_profile:
        content = resumes_svc.build_content_from_profile(profile_svc.get_full_profile(db, user["id"]))
    else:
        content = resumes_svc.empty_content()

    report = resumes_svc.ats_check(content)
    is_first = db.count("resumes", {"user_id": user["id"]}) == 0
    row = db.insert(
        "resumes",
        {
            "user_id": user["id"],
            "title": body.title.strip(),
            "target_role": body.target_role.strip(),
            "template": tpl,
            "is_default": is_first,
            "content": content,
            "ats_score": report["score"],
            "ats_report": report,
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_created",
        message=f"Created resume '{row['title']}'",
        entity_type="resume",
        entity_id=row["id"],
    )
    return row


# ── Dynamic /{resume_id} routes ─────────────────────────────────────────────
@router.get("/{resume_id}")
def get_resume(resume_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.get("resumes", resume_id, user_id=user["id"])
    if not row:
        raise NotFound("Resume not found.")
    return row


@router.put("/{resume_id}")
def update_resume(
    resume_id: str,
    body: ResumeUpdateIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    updates = body.model_dump(exclude_unset=True)
    if "title" in updates and updates["title"] is not None:
        updates["title"] = updates["title"].strip()
    if "target_role" in updates and updates["target_role"] is not None:
        updates["target_role"] = updates["target_role"].strip()
    if "template" in updates and updates["template"] is not None:
        updates["template"] = _check_template(updates["template"])
    if "content" in updates and updates["content"] is not None:
        content = resumes_svc.normalize_content(updates["content"])
        updates["content"] = content
        job_row = db.get("jobs", existing["job_id"]) if existing.get("job_id") else None
        report = resumes_svc.ats_check(content, job_row)
        updates["ats_score"] = report["score"]
        updates["ats_report"] = report

    row = db.update("resumes", resume_id, updates, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_updated",
        message=f"Updated resume '{row['title']}'",
        entity_type="resume",
        entity_id=resume_id,
    )
    return row


@router.delete("/{resume_id}")
def delete_resume(resume_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    if not db.delete("resumes", resume_id, user_id=user["id"]):
        raise NotFound("Resume not found.")
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_deleted",
        message="Deleted resume",
        entity_type="resume",
        entity_id=resume_id,
    )
    return {"ok": True}


@router.post("/{resume_id}/duplicate", status_code=201)
def duplicate_resume(resume_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    resumes_svc.check_resume_limit(db, user)
    copy_row = db.insert(
        "resumes",
        {
            "user_id": user["id"],
            "title": f"{existing['title']} (Copy)"[:150],
            "target_role": existing.get("target_role") or "",
            "template": existing.get("template") or "bunker",
            "is_default": False,
            "content": existing.get("content") or resumes_svc.empty_content(),
            "source_file_id": existing.get("source_file_id"),
            "job_id": existing.get("job_id"),
            "ats_score": existing.get("ats_score"),
            "ats_report": existing.get("ats_report") or {},
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_duplicated",
        message=f"Duplicated resume '{existing['title']}'",
        entity_type="resume",
        entity_id=copy_row["id"],
    )
    return copy_row


@router.post("/{resume_id}/default")
def set_default_resume(resume_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    db.update_where("resumes", {"user_id": user["id"]}, {"is_default": False})
    row = db.update("resumes", resume_id, {"is_default": True}, user_id=user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_default_set",
        message=f"Set default resume '{row['title']}'",
        entity_type="resume",
        entity_id=resume_id,
    )
    return row


@router.post("/{resume_id}/sync-profile")
def sync_resume_from_profile(resume_id: str, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    old_content = existing.get("content") or {}
    content = resumes_svc.build_content_from_profile(profile_svc.get_full_profile(db, user["id"]))
    if old_content.get("sections_order"):
        content["sections_order"] = old_content["sections_order"]
    if old_content.get("hidden_sections") is not None:
        content["hidden_sections"] = old_content["hidden_sections"]

    job_row = db.get("jobs", existing["job_id"]) if existing.get("job_id") else None
    report = resumes_svc.ats_check(content, job_row)
    row = db.update(
        "resumes",
        resume_id,
        {"content": content, "ats_score": report["score"], "ats_report": report},
        user_id=user["id"],
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_synced_profile",
        message=f"Synced resume '{row['title']}' from profile",
        entity_type="resume",
        entity_id=resume_id,
    )
    return row


@router.post("/{resume_id}/tailor", status_code=201)
def tailor_resume(
    resume_id: str,
    body: TailorIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    job_row = resumes_svc.resolve_job(db, user["id"], body.job_id)
    if not job_row:
        raise NotFound("Job not found.")
    new_row, changes = resumes_svc.tailor_resume(db, user, existing, job_row)
    return {**new_row, "changes": changes}


@router.get("/{resume_id}/ats-check")
def check_resume_ats(
    resume_id: str,
    job_id: Optional[str] = Query(None),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    target_job_id = job_id or existing.get("job_id")
    job_row = resumes_svc.resolve_job(db, user["id"], target_job_id) if target_job_id else None
    report = resumes_svc.ats_check(existing.get("content") or {}, job_row)
    db.update("resumes", resume_id, {"ats_score": report["score"], "ats_report": report}, user_id=user["id"])
    return report


@router.get("/{resume_id}/export")
def export_resume(
    resume_id: str,
    format: str = Query("pdf"),
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing = db.get("resumes", resume_id, user_id=user["id"])
    if not existing:
        raise NotFound("Resume not found.")
    data, content_type, ext = resume_render.render(
        existing.get("content") or {},
        template=existing.get("template") or "bunker",
        fmt=format,
    )
    fname = f"{_safe_filename(existing.get('title') or 'resume')}.{ext}"
    return Response(
        content=data,
        media_type=content_type,
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )
