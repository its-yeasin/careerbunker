"""Candidate profile aggregate: the single source of verified facts about the user.

Shared by profile routes, resume builder, matching engine, cover letters and the
application verification gate.
"""
from __future__ import annotations

from typing import Any, Dict, List

from app.db import Session

SECTIONS = ("experiences", "educations", "skills", "projects", "certifications")

# Fields an employer application commonly needs, with a human label.
CORE_FIELDS = {
    "full_name": "Full name",
    "email": "Email",
    "phone": "Phone",
    "location": "Location",
    "headline": "Headline",
    "summary": "Professional summary",
    "linkedin_url": "LinkedIn URL",
    "work_authorization": "Work authorization",
    "availability": "Availability",
    "salary_expectation_min": "Salary expectation",
}

# Fields that must be verified before they are sent to an employer automatically.
SUBMISSION_FIELDS = ("full_name", "email", "phone", "location", "work_authorization")


def _empty(value: Any) -> bool:
    return value is None or value == "" or value == [] or value == {}


def get_profile_row(db: Session, user_id: str) -> Dict[str, Any]:
    row = db.find_one("candidate_profiles", {"user_id": user_id})
    if row is None:
        row = db.insert("candidate_profiles", {"user_id": user_id})
    return row


def get_full_profile(db: Session, user_id: str) -> Dict[str, Any]:
    """Return ``{"profile", <sections>..., "completeness"}`` (see docs/API.md)."""
    full: Dict[str, Any] = {"profile": get_profile_row(db, user_id)}
    for section in SECTIONS:
        full[section] = db.find(section, {"user_id": user_id}, order_by="sort_order, created_at")
    full["completeness"] = compute_completeness(full)
    return full


def compute_completeness(full: Dict[str, Any]) -> Dict[str, Any]:
    profile = full.get("profile") or {}
    missing: List[str] = [key for key in CORE_FIELDS if _empty(profile.get(key))]
    checks = len(CORE_FIELDS) + 4
    done = len(CORE_FIELDS) - len(missing)
    for section, label in (("experiences", "experience"), ("educations", "education"), ("skills", "skills")):
        if full.get(section):
            done += 1
        else:
            missing.append(label)
    if len(full.get("skills") or []) >= 8:
        done += 1
    else:
        missing.append("more_skills")
    verified_fields = profile.get("verified_fields") or {}
    unverified = sum(1 for key in CORE_FIELDS if not _empty(profile.get(key)) and not verified_fields.get(key))
    for section in SECTIONS:
        unverified += sum(1 for row in full.get(section) or [] if not row.get("verified"))
    score = int(round(100 * done / checks))
    return {"score": max(0, min(100, score)), "missing": missing, "unverified_count": unverified}


def is_field_verified(profile: Dict[str, Any], field: str) -> bool:
    return bool((profile.get("verified_fields") or {}).get(field)) and not _empty(profile.get(field))


def verified_facts(full: Dict[str, Any]) -> Dict[str, Any]:
    """Only verified facts — the sole input allowed for AI generation and auto-submission."""
    profile = full.get("profile") or {}
    facts: Dict[str, Any] = {
        "profile": {k: v for k, v in profile.items() if is_field_verified(profile, k)},
    }
    for section in SECTIONS:
        facts[section] = [row for row in full.get(section) or [] if row.get("verified")]
    return facts


def skill_names(full: Dict[str, Any], verified_only: bool = False) -> List[str]:
    names: List[str] = []
    seen = set()
    for row in full.get("skills") or []:
        if verified_only and not row.get("verified"):
            continue
        name = (row.get("name") or "").strip()
        if name and name.lower() not in seen:
            seen.add(name.lower())
            names.append(name)
    for row in full.get("experiences") or []:
        if verified_only and not row.get("verified"):
            continue
        for tech in row.get("technologies") or []:
            tech = (tech or "").strip()
            if tech and tech.lower() not in seen:
                seen.add(tech.lower())
                names.append(tech)
    return names


def apply_parsed_resume(
    db: Session,
    user: Dict[str, Any],
    parsed: Dict[str, Any],
    *,
    mode: str = "merge",
    create_resume: bool = True,
    file_id: str | None = None,
) -> Dict[str, Any]:
    """Apply a ``ParsedResume`` dict into a user's profile.

    Every imported scalar field and section entry is stored strictly unverified
    (``verified=False``, ``source="resume_import"``) until the user confirms it.
    """
    from app.services import activity, keywords, plans, resumes as resumes_svc

    uid = user["id"]
    prof = get_profile_row(db, uid)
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
        if _empty(val):
            continue
        if mode == "replace":
            prof_updates[k] = val
            verified_fields.pop(k, None)
        elif _empty(prof.get(k)):
            prof_updates[k] = val
            verified_fields.pop(k, None)

    prof_updates["verified_fields"] = verified_fields
    db.update("candidate_profiles", prof["id"], prof_updates, user_id=uid)

    if mode == "replace":
        for sec in SECTIONS:
            db.delete_where(sec, {"user_id": uid})

    counts: Dict[str, int] = {sec: 0 for sec in SECTIONS}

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
                "verified": False,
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
                "description": str(item.get("description") or "").strip(),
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
                "role": str(item.get("role") or "").strip(),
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

    full = get_full_profile(db, uid)
    db.update("candidate_profiles", full["profile"]["id"], {"completeness": full["completeness"]["score"]}, user_id=uid)
    full["profile"]["completeness"] = full["completeness"]["score"]

    resume_id: str | None = None
    if create_resume:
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
                    "source_file_id": file_id,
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
