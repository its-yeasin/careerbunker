"""Account provisioning and serialization helpers."""
from __future__ import annotations

from typing import Any, Dict

from app.core.config import settings
from app.db import Session
from app.services import plans

# Common application questions seeded into every new Answer Library.
# Answers are intentionally EMPTY and unverified: CareerBunker never invents
# answers on the candidate's behalf. The user fills and verifies them.
DEFAULT_QUESTIONS = [
    ("work_authorization", "Are you legally authorized to work in the country where this job is located?", "yes_no", "eligibility"),
    ("visa_sponsorship", "Will you now or in the future require visa sponsorship?", "yes_no", "eligibility"),
    ("notice_period", "What is your notice period / earliest start date?", "text", "availability"),
    ("salary_expectation", "What are your salary expectations?", "text", "compensation"),
    ("relocation", "Are you willing to relocate?", "yes_no", "availability"),
    ("remote_experience", "Do you have experience working remotely? Describe your setup.", "text", "experience"),
    ("years_experience", "How many years of professional experience do you have?", "number", "experience"),
    ("why_company", "Why do you want to work at this company?", "text", "motivation"),
    ("why_role", "Why are you interested in this role?", "text", "motivation"),
    ("greatest_strength", "What is your greatest professional strength?", "text", "behavioral"),
    ("challenging_project", "Describe a challenging project you worked on and your impact.", "text", "behavioral"),
    ("how_heard", "How did you hear about this position?", "text", "general"),
    ("linkedin_profile", "LinkedIn profile URL", "url", "links"),
    ("github_profile", "GitHub profile URL", "url", "links"),
    ("portfolio", "Portfolio / personal website URL", "url", "links"),
    ("pronouns", "Pronouns (optional)", "text", "personal"),
    ("timezone_overlap", "Which time zones can you overlap with for meetings?", "text", "availability"),
    ("english_level", "What is your English proficiency level?", "choice", "personal"),
    ("background_check", "Are you willing to undergo a background check?", "yes_no", "eligibility"),
    ("over_18", "Are you at least 18 years of age?", "yes_no", "eligibility"),
]


def provision_user(db: Session, user: Dict[str, Any]) -> None:
    """Create the per-user rows every account needs."""
    uid = user["id"]
    if not db.find_one("candidate_profiles", {"user_id": uid}):
        db.insert("candidate_profiles", {"user_id": uid, "full_name": user.get("full_name", ""), "email": user["email"]})
    if not db.find_one("job_preferences", {"user_id": uid}):
        db.insert("job_preferences", {"user_id": uid})
    if not db.find_one("automation_settings", {"user_id": uid}):
        db.insert(
            "automation_settings",
            {"user_id": uid, "discovery_interval_minutes": max(settings.default_discovery_interval_minutes, plans.limit(user, "min_discovery_interval_minutes"))},
        )
    if db.count("answer_entries", {"user_id": uid}) == 0:
        for key, question, atype, category in DEFAULT_QUESTIONS:
            db.insert(
                "answer_entries",
                {"user_id": uid, "question_key": key, "question": question, "answer": "", "answer_type": atype, "category": category, "verified": False},
            )
    # Public, policy-friendly sources are enabled by default (no credentials needed).
    for source_key in ("remoteok", "weworkremotely", "remotive", "arbeitnow"):
        if not db.find_one("platform_connections", {"user_id": uid, "source_key": source_key}):
            db.insert("platform_connections", {"user_id": uid, "source_key": source_key, "enabled": True, "status": "connected", "config": {}})


def public_user(user: Dict[str, Any]) -> Dict[str, Any]:
    plan = plans.plan_for(user)
    return {
        "id": user["id"],
        "email": user["email"],
        "full_name": user.get("full_name") or "",
        "role": user.get("role", "user"),
        "plan": user.get("plan", "free"),
        "plan_name": plan["name"],
        "plan_limits": plan["limits"],
        "is_active": bool(user.get("is_active", True)),
        "email_verified": bool(user.get("email_verified_at")),
        "timezone": user.get("timezone") or "UTC",
        "onboarding_completed": bool(user.get("onboarding_completed")),
        "created_at": user.get("created_at"),
        "last_login_at": user.get("last_login_at"),
    }
