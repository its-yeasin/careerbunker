"""Candidate profile CRUD, verification, and resume import routes."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import CurrentUser, get_current_user
from app.core.config import settings
from app.core.errors import AppError, NotFound
from app.db import Session, get_db
from app.db.schema import TABLE_MAP
from app.services import activity, keywords, profile as profile_svc, resume_parser, resumes as resumes_svc, storage

router = APIRouter(prefix="/profile", tags=["profile"])

_PROFILE_IMMUTABLE = {"id", "user_id", "created_at", "updated_at", "completeness", "verified_fields"}
_PROFILE_ALLOWED = set(TABLE_MAP["candidate_profiles"].column_names) - _PROFILE_IMMUTABLE

_SECTION_ALLOWED: Dict[str, set[str]] = {
    sec: set(TABLE_MAP[sec].column_names) - {"id", "user_id", "created_at", "updated_at"}
    for sec in profile_svc.SECTIONS
}
_SECTION_REQUIRED: Dict[str, str] = {
    "experiences": "company",
    "educations": "institution",
    "skills": "name",
    "projects": "name",
    "certifications": "name",
}
_ALLOWED_IMPORT_EXTS = (".pdf", ".docx", ".txt", ".md", ".rtf")
_ALLOWED_IMPORT_TYPES = set(storage.ALLOWED_UPLOAD_TYPES.keys())


def _is_empty(val: Any) -> bool:
    return val is None or val == "" or val == [] or val == {}


def _sync_and_return_profile(db: Session, user_id: str) -> Dict[str, Any]:
    full = profile_svc.get_full_profile(db, user_id)
    score = int(full["completeness"]["score"])
    if int(full["profile"].get("completeness") or 0) != score:
        updated = db.update("candidate_profiles", full["profile"]["id"], {"completeness": score}, user_id=user_id)
        if updated:
            full["profile"] = updated
    return full


def _validate_section(section: str) -> str:
    sec = (section or "").strip().lower()
    if sec not in profile_svc.SECTIONS:
        raise NotFound(f"Unknown profile section '{section}'.")
    return sec


# ── Schemas ─────────────────────────────────────────────────────────────────
class VerifyIn(BaseModel):
    section: str = "profile"
    ids: Optional[List[str]] = None
    fields: Optional[List[str]] = None
    all: bool = False


class ReorderIn(BaseModel):
    ids: List[str] = Field(default_factory=list)


class ImportApplyIn(BaseModel):
    parsed: Dict[str, Any]
    mode: str = "merge"
    create_resume: bool = True
    file_id: Optional[str] = None


class DictBody(BaseModel):
    model_config = ConfigDict(extra="allow")


# ── Static routes MUST precede /{section} dynamic routes ────────────────────
@router.get("")
def get_profile(user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    return _sync_and_return_profile(db, user["id"])


@router.put("")
def update_profile(body: DictBody, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    payload = body.model_dump()
    keep_unverified = bool(payload.pop("_keep_unverified", False))
    prof = profile_svc.get_profile_row(db, user["id"])
    verified_fields = dict(prof.get("verified_fields") or {})

    updates: Dict[str, Any] = {}
    for k, v in payload.items():
        if k not in _PROFILE_ALLOWED:
            continue
        updates[k] = v
        if not keep_unverified:
            if _is_empty(v):
                verified_fields.pop(k, None)
            else:
                verified_fields[k] = True
        elif v != prof.get(k):
            verified_fields.pop(k, None)

    if updates:
        updates["verified_fields"] = verified_fields
        db.update("candidate_profiles", prof["id"], updates, user_id=user["id"])
        activity.record(
            db,
            user_id=user["id"],
            actor="user",
            category="profile",
            action="profile_updated",
            message=f"Updated profile fields: {', '.join(sorted(k for k in updates if k != 'verified_fields'))}",
            entity_type="candidate_profile",
            entity_id=prof["id"],
        )
    return _sync_and_return_profile(db, user["id"])


@router.post("/verify")
def verify_profile(body: VerifyIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    sec = (body.section or "profile").strip().lower()
    uid = user["id"]
    if sec == "profile":
        prof = profile_svc.get_profile_row(db, uid)
        verified_fields = dict(prof.get("verified_fields") or {})
        target_fields = list(_PROFILE_ALLOWED) if body.all else [f for f in (body.fields or []) if f in _PROFILE_ALLOWED]
        changed = 0
        for f in target_fields:
            if not _is_empty(prof.get(f)):
                verified_fields[f] = True
                changed += 1
        db.update("candidate_profiles", prof["id"], {"verified_fields": verified_fields}, user_id=uid)
        activity.record(
            db,
            user_id=uid,
            actor="user",
            category="profile",
            action="profile_verified",
            message=f"Verified {changed} profile field(s)",
            entity_type="candidate_profile",
            entity_id=prof["id"],
        )
    elif sec in profile_svc.SECTIONS:
        if body.all:
            count = db.update_where(sec, {"user_id": uid}, {"verified": True})
        else:
            count = 0
            for item_id in body.ids or []:
                if db.update(sec, item_id, {"verified": True}, user_id=uid):
                    count += 1
        activity.record(
            db,
            user_id=uid,
            actor="user",
            category="profile",
            action="profile_verified",
            message=f"Verified {count} item(s) in {sec}",
            entity_type=sec,
        )
    else:
        raise AppError(f"Unknown section '{body.section}'.", code="invalid_section")

    return _sync_and_return_profile(db, uid)


@router.post("/import")
async def import_resume(
    request: Request,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ctype_hdr = (request.headers.get("content-type") or "").lower()
    file_id: Optional[str] = None

    if "multipart/form-data" in ctype_hdr:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise AppError("Attach a resume file under the 'file' field.", code="missing_file")
        filename = getattr(upload, "filename", None) or "resume.txt"
        declared = getattr(upload, "content_type", None) or ""
        guessed = storage.guess_type(filename, declared)
        ext_ok = filename.lower().endswith(_ALLOWED_IMPORT_EXTS)
        if not ext_ok and guessed not in _ALLOWED_IMPORT_TYPES:
            raise AppError(
                "Unsupported file format. Upload a PDF, DOCX, TXT, MD, or RTF resume.",
                code="unsupported_file_type",
            )
        try:
            raw = await upload.read()
        finally:
            await upload.close()
        max_bytes = settings.max_upload_mb * 1024 * 1024
        if len(raw) > max_bytes:
            raise AppError(
                f"File exceeds the {settings.max_upload_mb} MB limit.",
                code="file_too_large",
                status_code=413,
            )
        if not raw:
            raise AppError("The uploaded file is empty.", code="empty_file")
        stored = storage.save_bytes(
            db,
            user_id=user["id"],
            kind="resume_upload",
            filename=filename,
            content=raw,
            content_type=guessed,
        )
        file_id = stored["id"]
        result = resume_parser.parse_resume(content=raw, filename=filename, content_type=guessed)
    else:
        try:
            data = await request.json()
        except Exception as exc:
            raise AppError("Send multipart 'file' or JSON {'text': '...'}", code="invalid_request") from exc
        raw_text = (data or {}).get("text") if isinstance(data, dict) else None
        if not isinstance(raw_text, str) or not raw_text.strip():
            raise AppError("Provide non-empty resume 'text'.", code="missing_text")
        if len(raw_text) > 250_000:
            raise AppError("Resume text is too large.", code="text_too_large", status_code=413)
        result = resume_parser.parse_resume(text=raw_text, filename="resume.txt")

    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="resume_imported",
        message=f"Parsed resume using {result['engine']} engine",
        entity_type="stored_file" if file_id else None,
        entity_id=file_id,
    )
    return {
        "file_id": file_id,
        "text_preview": (result.get("text") or "")[:2000],
        "parsed": result["parsed"],
        "warnings": result["warnings"],
        "engine": result["engine"],
    }


@router.post("/import/apply")
def apply_import(body: ImportApplyIn, user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)):
    uid = user["id"]
    mode = (body.mode or "merge").strip().lower()
    if mode not in ("merge", "replace"):
        raise AppError("mode must be 'merge' or 'replace'.", code="invalid_mode")

    if body.file_id:
        f_row = db.get("stored_files", body.file_id, user_id=uid)
        if not f_row:
            raise NotFound("Uploaded resume file not found.")

    parsed = body.parsed or {}
    prof = profile_svc.get_profile_row(db, uid)
    verified_fields = dict(prof.get("verified_fields") or {})

    scalar_keys = (
        "full_name", "headline", "email", "phone", "location",
        "website", "linkedin_url", "github_url", "portfolio_url",
        "summary", "years_experience", "languages",
    )
    prof_updates: Dict[str, Any] = {"source": "resume_import"}
    for k in scalar_keys:
        if k not in parsed:
            continue
        val = parsed.get(k)
        if _is_empty(val):
            continue
        if mode == "replace":
            prof_updates[k] = val
            verified_fields.pop(k, None)
        else:
            if _is_empty(prof.get(k)):
                prof_updates[k] = val
                verified_fields.pop(k, None)

    prof_updates["verified_fields"] = verified_fields
    db.update("candidate_profiles", prof["id"], prof_updates, user_id=uid)

    if mode == "replace":
        for sec in profile_svc.SECTIONS:
            db.delete_where(sec, {"user_id": uid})

    counts: Dict[str, int] = {sec: 0 for sec in profile_svc.SECTIONS}

    # Existing keys for merge deduplication
    existing_exp = {
        (
            str(r.get("company") or "").strip().lower(),
            str(r.get("title") or "").strip().lower(),
            str(r.get("start_date") or "").strip(),
        )
        for r in db.find("experiences", {"user_id": uid})
    }
    base_order = db.count("experiences", {"user_id": uid})
    for idx, item in enumerate(parsed.get("experiences") or []):
        if not isinstance(item, dict):
            continue
        company = str(item.get("company") or "").strip()
        title = str(item.get("title") or "").strip()
        if not company and not title:
            continue
        key = (company.lower(), title.lower(), str(item.get("start_date") or "").strip())
        if mode == "merge" and key in existing_exp:
            continue
        existing_exp.add(key)
        db.insert(
            "experiences",
            {
                "user_id": uid,
                "company": company or title,
                "title": title or company,
                "location": str(item.get("location") or "").strip(),
                "start_date": item.get("start_date") or None,
                "end_date": None if item.get("is_current") else (item.get("end_date") or None),
                "is_current": bool(item.get("is_current")),
                "description": str(item.get("description") or "").strip(),
                "highlights": [str(h).strip() for h in (item.get("highlights") or []) if str(h).strip()],
                "technologies": [str(t).strip() for t in (item.get("technologies") or []) if str(t).strip()],
                "sort_order": base_order + idx,
                "verified": False,  # ALWAYS unverified on import
            },
        )
        counts["experiences"] += 1

    existing_edu = {
        (str(r.get("institution") or "").strip().lower(), str(r.get("degree") or "").strip().lower())
        for r in db.find("educations", {"user_id": uid})
    }
    base_order = db.count("educations", {"user_id": uid})
    for idx, item in enumerate(parsed.get("educations") or []):
        if not isinstance(item, dict):
            continue
        inst = str(item.get("institution") or "").strip()
        deg = str(item.get("degree") or "").strip()
        if not inst and not deg:
            continue
        key = (inst.lower(), deg.lower())
        if mode == "merge" and key in existing_edu:
            continue
        existing_edu.add(key)
        db.insert(
            "educations",
            {
                "user_id": uid,
                "institution": inst or deg,
                "degree": deg,
                "field_of_study": str(item.get("field_of_study") or "").strip(),
                "start_date": item.get("start_date") or None,
                "end_date": item.get("end_date") or None,
                "grade": str(item.get("grade") or "").strip(),
                "sort_order": base_order + idx,
                "verified": False,
            },
        )
        counts["educations"] += 1

    existing_skills = {str(r.get("name") or "").strip().lower() for r in db.find("skills", {"user_id": uid})}
    base_order = db.count("skills", {"user_id": uid})
    for idx, item in enumerate(parsed.get("skills") or []):
        if isinstance(item, str):
            name, cat = item.strip(), keywords.guess_category(item)
        elif isinstance(item, dict):
            name = str(item.get("name") or "").strip()
            cat = str(item.get("category") or keywords.guess_category(name)).strip()
        else:
            continue
        if not name:
            continue
        if mode == "merge" and name.lower() in existing_skills:
            continue
        existing_skills.add(name.lower())
        db.insert(
            "skills",
            {
                "user_id": uid,
                "name": name,
                "category": cat or "technical",
                "sort_order": base_order + idx,
                "verified": False,
            },
        )
        counts["skills"] += 1

    existing_projs = {str(r.get("name") or "").strip().lower() for r in db.find("projects", {"user_id": uid})}
    base_order = db.count("projects", {"user_id": uid})
    for idx, item in enumerate(parsed.get("projects") or []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        if mode == "merge" and name.lower() in existing_projs:
            continue
        existing_projs.add(name.lower())
        db.insert(
            "projects",
            {
                "user_id": uid,
                "name": name,
                "url": str(item.get("url") or "").strip(),
                "description": str(item.get("description") or "").strip(),
                "technologies": [str(t).strip() for t in (item.get("technologies") or []) if str(t).strip()],
                "sort_order": base_order + idx,
                "verified": False,
            },
        )
        counts["projects"] += 1

    existing_certs = {str(r.get("name") or "").strip().lower() for r in db.find("certifications", {"user_id": uid})}
    base_order = db.count("certifications", {"user_id": uid})
    for idx, item in enumerate(parsed.get("certifications") or []):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        if mode == "merge" and name.lower() in existing_certs:
            continue
        existing_certs.add(name.lower())
        db.insert(
            "certifications",
            {
                "user_id": uid,
                "name": name,
                "issuer": str(item.get("issuer") or "").strip(),
                "issued_date": item.get("issued_date") or None,
                "sort_order": base_order + idx,
                "verified": False,
            },
        )
        counts["certifications"] += 1

    full = _sync_and_return_profile(db, uid)

    resume_id: Optional[str] = None
    if body.create_resume:
        from app.services import plans

        existing_resumes = db.count("resumes", {"user_id": uid})
        if existing_resumes < plans.limit(user, "resumes"):
            content = resumes_svc.build_content_from_profile(full)
            report = resumes_svc.ats_check(content)
            label = full["profile"].get("full_name") or user.get("full_name") or "Imported"
            r_row = db.insert(
                "resumes",
                {
                    "user_id": uid,
                    "title": f"{label} — Imported Resume"[:120],
                    "target_role": str(full["profile"].get("headline") or "").strip(),
                    "template": "bunker",
                    "is_default": existing_resumes == 0,
                    "content": content,
                    "source_file_id": body.file_id,
                    "ats_score": report["score"],
                    "ats_report": report,
                },
            )
            resume_id = r_row["id"]

    activity.record(
        db,
        user_id=uid,
        actor="user",
        category="profile",
        action="resume_import_applied",
        message=f"Applied resume import ({mode}): {counts}",
        entity_type="candidate_profile",
        entity_id=full["profile"]["id"],
        data={"mode": mode, "counts": counts, "resume_id": resume_id},
    )
    return {"profile": full, "resume_id": resume_id, "counts": counts}


# ── Dynamic section routes ──────────────────────────────────────────────────
@router.post("/{section}/reorder")
def reorder_section(
    section: str,
    body: ReorderIn,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sec = _validate_section(section)
    for idx, item_id in enumerate(body.ids):
        db.update(sec, item_id, {"sort_order": idx}, user_id=user["id"])
    activity.record(db, user_id=user["id"], actor="user", category="profile", action="section_reordered", message=f"Reordered {sec}")
    return {"ok": True}


@router.post("/{section}", status_code=201)
def create_section_item(
    section: str,
    body: DictBody,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sec = _validate_section(section)
    payload = body.model_dump()
    allowed = _SECTION_ALLOWED[sec]
    data = {k: v for k, v in payload.items() if k in allowed}

    req_col = _SECTION_REQUIRED[sec]
    if not str(data.get(req_col) or "").strip():
        raise AppError(f"Field '{req_col}' is required.", code="missing_field")
    if sec == "experiences" and not str(data.get("title") or "").strip():
        raise AppError("Field 'title' is required.", code="missing_field")

    # User-created rows default verified=True unless caller explicitly passes verified=False
    if "verified" not in payload:
        data["verified"] = True
    else:
        data["verified"] = bool(payload["verified"])

    if "sort_order" not in data:
        data["sort_order"] = db.count(sec, {"user_id": user["id"]})
    if sec == "skills" and not data.get("category"):
        data["category"] = keywords.guess_category(str(data["name"]))

    data["user_id"] = user["id"]
    row = db.insert(sec, data)
    _sync_and_return_profile(db, user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="section_item_created",
        message=f"Added item in {sec}",
        entity_type=sec,
        entity_id=row["id"],
    )
    return row


@router.put("/{section}/{item_id}")
def update_section_item(
    section: str,
    item_id: str,
    body: DictBody,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sec = _validate_section(section)
    existing = db.get(sec, item_id, user_id=user["id"])
    if not existing:
        raise NotFound("Profile item not found.")
    allowed = _SECTION_ALLOWED[sec]
    data = {k: v for k, v in body.model_dump().items() if k in allowed}
    row = db.update(sec, item_id, data, user_id=user["id"])
    _sync_and_return_profile(db, user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="section_item_updated",
        message=f"Updated item in {sec}",
        entity_type=sec,
        entity_id=item_id,
    )
    return row


@router.delete("/{section}/{item_id}")
def delete_section_item(
    section: str,
    item_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sec = _validate_section(section)
    deleted = db.delete(sec, item_id, user_id=user["id"])
    if not deleted:
        raise NotFound("Profile item not found.")
    _sync_and_return_profile(db, user["id"])
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="profile",
        action="section_item_deleted",
        message=f"Deleted item from {sec}",
        entity_type=sec,
        entity_id=item_id,
    )
    return {"ok": True}
