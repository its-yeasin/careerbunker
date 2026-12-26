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
