"""Application lifecycle, verification gate, packet builder, submission & auto-queue tasks.

CRITICAL RULES:
* Never submit fabricated or unverified candidate data.
* Every status transition writes ``application_events``, ``activity_logs``, and
  a notification when meaningful.
* Sibling services (``resumes``, ``cover_letters``, ``answers``) may be built
  concurrently; always import them lazily inside functions with safe fallbacks.
"""
from __future__ import annotations

import logging
import re
from datetime import timedelta
from typing import Any, Dict, List, Optional, Tuple

from app.core.errors import AppError, Conflict, NotFound
from app.db import Session, iso, now_iso, session_scope, utcnow
from app.services import activity, notifications, plans, profile as profile_svc, submitters, system
from app.workers.queue import enqueue, task

log = logging.getLogger(__name__)

VALID_STATUSES = (
    "draft",
    "pending_approval",
    "approved",
    "needs_manual_action",
    "failed",
    "submitted",
    "interviewing",
    "offer",
    "accepted",
    "rejected",
    "withdrawn",
)

QUEUE_STATUSES = ("pending_approval", "approved", "needs_manual_action", "failed", "draft")
PIPELINE_COLUMNS: List[Tuple[str, str]] = [
    ("needs_manual_action", "Needs Action"),
    ("submitted", "Submitted"),
    ("interviewing", "Interviewing"),
    ("offer", "Offer"),
    ("accepted", "Accepted"),
    ("rejected", "Rejected"),
    ("withdrawn", "Withdrawn"),
]
SUBMITTED_STAGES = frozenset({"submitted", "interviewing", "offer", "accepted", "rejected"})
EARLIER_THAN_INTERVIEW = frozenset({"draft", "pending_approval", "approved", "needs_manual_action", "failed", "submitted"})

ALLOWED_TRANSITIONS: Dict[str, frozenset[str]] = {
    "draft": frozenset({"pending_approval", "needs_manual_action", "approved", "submitted", "withdrawn", "failed"}),
    "pending_approval": frozenset({"draft", "approved", "needs_manual_action", "submitted", "rejected", "withdrawn", "failed"}),
    "approved": frozenset({"pending_approval", "submitted", "needs_manual_action", "failed", "withdrawn"}),
    "needs_manual_action": frozenset({"draft", "pending_approval", "approved", "submitted", "rejected", "withdrawn", "failed"}),
    "failed": frozenset({"draft", "pending_approval", "approved", "needs_manual_action", "submitted", "withdrawn"}),
    "submitted": frozenset({"interviewing", "offer", "accepted", "rejected", "withdrawn"}),
    "interviewing": frozenset({"submitted", "offer", "accepted", "rejected", "withdrawn"}),
    "offer": frozenset({"interviewing", "accepted", "rejected", "withdrawn"}),
    "accepted": frozenset({"withdrawn"}),
    "rejected": frozenset(),
    "withdrawn": frozenset(),
}

STANDARD_QUESTIONS: List[Tuple[str, str]] = [
    ("work_authorization", "Are you legally authorized to work in the country where this job is located?"),
    ("visa_sponsorship", "Will you now or in the future require visa sponsorship?"),
]

_STOP_WORDS = frozenset({"a", "an", "the", "are", "is", "you", "your", "to", "in", "of", "for", "do", "will", "now", "or", "and", "this", "where", "what", "how", "have"})


# ── Helpers & lazy sibling access ───────────────────────────────────────────
def _tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", (text or "").lower()) if len(t) > 1 and t not in _STOP_WORDS}


def _format_work_auth(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, list):
        parts: List[str] = []
        for item in value:
            if isinstance(item, dict):
                country = (item.get("country") or "").strip()
                status = (item.get("status") or "").strip()
                note = (item.get("note") or "").strip()
                label = " — ".join(p for p in [f"{country}: {status}".strip(": "), note] if p)
                if label:
                    parts.append(label)
            elif item:
                parts.append(str(item).strip())
        return "; ".join(parts)
    if isinstance(value, dict):
        return "; ".join(f"{k}: {v}" for k, v in value.items() if v)
    return str(value).strip() if value is not None else ""


def _fallback_answer_for_profile_field(profile: Dict[str, Any], question: str, key: str = "") -> Optional[Dict[str, Any]]:
    q = f"{key} {question}".lower()
    if "authorized to work" in q or "work_authorization" in q or "work authorization" in q:
        if profile_svc.is_field_verified(profile, "work_authorization"):
            val = _format_work_auth(profile.get("work_authorization"))
            if val:
                return {"answer": val, "verified": True, "source": "profile", "field": "work_authorization"}
    if "visa" in q or "sponsorship" in q:
        if profile_svc.is_field_verified(profile, "requires_sponsorship"):
            val = "Yes" if profile.get("requires_sponsorship") else "No"
            return {"answer": val, "verified": True, "source": "profile", "field": "requires_sponsorship"}
    if "relocate" in q or "relocation" in q:
        if profile_svc.is_field_verified(profile, "willing_to_relocate"):
            val = "Yes" if profile.get("willing_to_relocate") else "No"
            return {"answer": val, "verified": True, "source": "profile", "field": "willing_to_relocate"}
    if "linkedin" in q and profile_svc.is_field_verified(profile, "linkedin_url"):
        return {"answer": str(profile["linkedin_url"]), "verified": True, "source": "profile", "field": "linkedin_url"}
    if "github" in q and profile_svc.is_field_verified(profile, "github_url"):
        return {"answer": str(profile["github_url"]), "verified": True, "source": "profile", "field": "github_url"}
    if ("portfolio" in q or "website" in q) and (
        profile_svc.is_field_verified(profile, "portfolio_url") or profile_svc.is_field_verified(profile, "website")
    ):
        field = "portfolio_url" if profile_svc.is_field_verified(profile, "portfolio_url") else "website"
        return {"answer": str(profile[field]), "verified": True, "source": "profile", "field": field}
    if "notice period" in q or "availability" in q or "earliest start" in q:
        if profile_svc.is_field_verified(profile, "availability"):
            return {"answer": str(profile["availability"]), "verified": True, "source": "profile", "field": "availability"}
        if profile_svc.is_field_verified(profile, "notice_period_days"):
            return {"answer": f"{profile['notice_period_days']} days", "verified": True, "source": "profile", "field": "notice_period_days"}
    if "years of" in q and "experience" in q and profile_svc.is_field_verified(profile, "years_experience"):
        return {"answer": str(profile["years_experience"]), "verified": True, "source": "profile", "field": "years_experience"}
    if "salary" in q and profile_svc.is_field_verified(profile, "salary_expectation_min"):
        lo = profile.get("salary_expectation_min")
        hi = profile.get("salary_expectation_max")
        cur = profile.get("salary_currency") or "USD"
        period = profile.get("salary_period") or "year"
        text = f"{cur} {lo}–{hi}/{period}" if hi else f"{cur} {lo}/{period}"
        return {"answer": text, "verified": True, "source": "profile", "field": "salary_expectation_min"}
    return None


def _answer_for_profile_field(db: Session, user_id: str, profile: Dict[str, Any], question: str, key: str = "") -> Optional[Dict[str, Any]]:
    try:
        from app.services import answers as answers_svc  # type: ignore[import-not-found]

        fn = getattr(answers_svc, "answer_for_profile_field", None)
        if callable(fn):
            res = fn({"profile": profile}, question)
            if isinstance(res, tuple) and len(res) >= 2:
                val, is_ver = res[0], res[1]
                if val is not None and str(val).strip():
                    return {"answer": str(val).strip(), "verified": bool(is_ver), "source": "profile"}
                return None
    except (ModuleNotFoundError, ImportError):
        pass
    return _fallback_answer_for_profile_field(profile, question, key)


def _match_questions_from_library(db: Session, user_id: str, questions: List[str], platform: str = "") -> List[Dict[str, Any]]:
    try:
        from app.services import answers as answers_svc  # type: ignore[import-not-found]

        fn = getattr(answers_svc, "match_questions", None)
        if callable(fn):
            try:
                matched = fn(db, user_id, questions, platform=platform)
                if isinstance(matched, list):
                    return matched
            except TypeError:
                matched = fn(db, user_id, questions)
                if isinstance(matched, list):
                    return matched
    except (ModuleNotFoundError, ImportError):
        pass

    entries = db.find("answer_entries", {"user_id": user_id})
    results: List[Dict[str, Any]] = []
    for q in questions:
        qt = _tokens(q)
        best: Optional[Dict[str, Any]] = None
        best_score = 0.0
        for row in entries:
            if row.get("platform") and platform and row["platform"].lower() != platform.lower():
                continue
            rt = _tokens(row.get("question") or "")
            if not qt or not rt:
                continue
            overlap = len(qt & rt)
            union = len(qt | rt)
            score = overlap / union if union else 0.0
            if (row.get("question") or "").strip().lower() == q.strip().lower():
                score = 1.0
            # Slight tie-breaker favoring verified/non-empty entries and platform matches
            effective = score + (0.01 if row.get("verified") else 0.0) + (0.005 if (row.get("answer") or "").strip() else 0.0)
            if score >= 0.45 and effective > best_score:
                best_score = effective
                best = row
        results.append({"question": q, "match": best, "confidence": min(1.0, round(best_score, 3)) if best else 0.0})
    return results


def _collect_job_questions(job: Optional[Dict[str, Any]]) -> List[Tuple[str, str]]:
    items: List[Tuple[str, str]] = list(STANDARD_QUESTIONS)
    seen = {q.lower() for _, q in items}
    if job and isinstance(job.get("raw"), dict):
        raw_qs = job["raw"].get("questions") or []
        if isinstance(raw_qs, list):
            for entry in raw_qs:
                if isinstance(entry, str):
                    text = entry.strip()
                elif isinstance(entry, dict):
                    text = str(entry.get("question") or entry.get("label") or entry.get("text") or "").strip()
                else:
                    continue
                if text and text.lower() not in seen:
                    seen.add(text.lower())
                    items.append(("", text))
    return items


def map_answers(db: Session, user_id: str, job: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Map standard + job questions to verified profile facts or Answer Library entries."""
    profile = profile_svc.get_profile_row(db, user_id)
    q_pairs = _collect_job_questions(job)
    platform = (job.get("source") or "") if job else ""
    matches = _match_questions_from_library(db, user_id, [q for _, q in q_pairs], platform=platform)
    out: List[Dict[str, Any]] = []
    for (key, question), matched in zip(q_pairs, matches):
        entry = matched.get("match") if isinstance(matched, dict) else None
        if entry and (entry.get("answer") or "").strip():
            out.append(
                {
                    "question": question,
                    "question_key": key or entry.get("question_key") or "",
                    "answer": str(entry["answer"]).strip(),
                    "verified": bool(entry.get("verified")),
                    "source": "library",
                    "answer_entry_id": entry["id"],
                    "required": True,
                }
            )
            continue
        prof_ans = _answer_for_profile_field(db, user_id, profile, question, key=key)
        if prof_ans and (prof_ans.get("answer") or "").strip():
            out.append(
                {
                    "question": question,
                    "question_key": key,
                    "answer": str(prof_ans["answer"]).strip(),
                    "verified": bool(prof_ans.get("verified")),
                    "source": "profile",
                    "required": True,
                }
            )
            continue
        out.append(
            {
                "question": question,
                "question_key": key,
                "answer": "",
                "verified": False,
                "source": "missing",
                "answer_entry_id": entry["id"] if entry else None,
                "required": True,
            }
        )
    return out


def _get_default_resume(db: Session, user_id: str) -> Optional[Dict[str, Any]]:
    try:
        from app.services import resumes as resumes_svc  # type: ignore[import-not-found]

        fn = getattr(resumes_svc, "get_default_resume", None)
        if callable(fn):
            row = fn(db, user_id)
            if row:
                return row
    except (ModuleNotFoundError, ImportError):
        pass
    row = db.find_one("resumes", {"user_id": user_id, "is_default": True})
    if row:
        return row
    return db.find_one("resumes", {"user_id": user_id}, order_by="updated_at DESC")


def _maybe_generate_cover_letter(
    db: Session,
    user: Dict[str, Any],
    job: Optional[Dict[str, Any]],
    resume_id: Optional[str],
) -> Optional[Dict[str, Any]]:
    if not job:
        return None
    try:
        from app.services import cover_letters as cl_svc  # type: ignore[import-not-found]

        fn = getattr(cl_svc, "generate", None)
        if not callable(fn):
            return None
        resume_row = db.get("resumes", resume_id, user_id=user["id"]) if resume_id else None
        return fn(db, user, job, resume_row=resume_row)
    except (ModuleNotFoundError, ImportError):
        return None
    except Exception as exc:  # noqa: BLE001
        log.warning("Auto cover letter generation skipped for user %s job %s: %s", user["id"], job.get("id"), exc)
        return None


def _export_resume_bytes(db: Session, user_id: str, resume_id: Optional[str]) -> Tuple[Optional[bytes], str, str]:
    if not resume_id:
        return None, "pdf", "application/pdf"
    resume = db.get("resumes", resume_id, user_id=user_id)
    if not resume:
        return None, "pdf", "application/pdf"
    try:
        from app.services import resume_render  # type: ignore[import-not-found]

        fn = getattr(resume_render, "render", None)
        if callable(fn):
            data, ctype, ext = fn(resume.get("content") or {}, resume.get("template") or "bunker", "pdf")
            if isinstance(data, (bytes, bytearray)) and data:
                return bytes(data), str(ext or "pdf"), str(ctype or "application/pdf")
    except (ModuleNotFoundError, ImportError):
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("Resume PDF render failed for %s, using text fallback: %s", resume_id, exc)

    # Safe fallback: plain-text resume rendered strictly from stored content.
    content = resume.get("content") if isinstance(resume.get("content"), dict) else {}
    basics = content.get("basics") if isinstance(content.get("basics"), dict) else {}
    lines: List[str] = [resume.get("title") or "Resume"]
    if basics.get("name"):
        lines.append(str(basics["name"]))
    contact = " | ".join(str(basics[k]) for k in ("email", "phone", "location", "website", "linkedin", "github") if basics.get(k))
    if contact:
        lines.append(contact)
    if content.get("summary"):
        lines.extend(["", "SUMMARY", str(content["summary"])])
    for exp in content.get("experience") or []:
        if isinstance(exp, dict):
            lines.extend(["", f"{exp.get('title', '')} — {exp.get('company', '')} ({exp.get('start', '')}–{exp.get('end') or 'Present'})"])
            for b in exp.get("bullets") or []:
                lines.append(f"  - {b}")
    for grp in content.get("skills") or []:
        if isinstance(grp, dict):
            items = ", ".join(str(x) for x in grp.get("items") or [])
            lines.append(f"{grp.get('group', 'Skills')}: {items}")
    return "\n".join(lines).encode("utf-8"), "txt", "text/plain"


def count_submitted_today(db: Session, user_id: str) -> int:
    today_start = utcnow().strftime("%Y-%m-%dT00:00:00Z")
    return int(
        db.scalar(
            "SELECT COUNT(*) FROM applications WHERE user_id = ? AND submitted_at IS NOT NULL AND submitted_at >= ?",
            [user_id, today_start],
        )
        or 0
    )


def _record_event(
    db: Session,
    *,
    user_id: str,
    application_id: str,
    event_type: str,
    message: str,
    actor: str = "user",
    from_status: Optional[str] = None,
    to_status: Optional[str] = None,
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    return db.insert(
        "application_events",
        {
            "user_id": user_id,
            "application_id": application_id,
            "event_type": event_type,
            "from_status": from_status,
            "to_status": to_status,
            "message": message,
            "actor": actor,
            "data": data or {},
        },
    )  # type: ignore[return-value]


# ── Verification gate ───────────────────────────────────────────────────────
def verification_issues(db: Session, user: Dict[str, Any], app_row: Dict[str, Any], for_auto: bool = False) -> List[Dict[str, Any]]:
    """Evaluate all safety and verification gates for an application.

    Returns a list of ``{"code", "message", "field"?}`` dicts using exact codes
    from docs/API.md.
    """
    uid = user["id"]
    issues: List[Dict[str, Any]] = []
    profile = profile_svc.get_profile_row(db, uid)
    auto_settings = notifications.get_automation_settings(db, uid)
    job = db.get("jobs", app_row["job_id"]) if app_row.get("job_id") else None

    # 1. Required profile fields verified
    for field in profile_svc.SUBMISSION_FIELDS:
        if not profile_svc.is_field_verified(profile, field):
            label = profile_svc.CORE_FIELDS.get(field, field)
            issues.append(
                {
                    "code": "unverified_profile_field",
                    "field": field,
                    "message": f"Profile field '{label}' must be filled and verified before submission.",
                }
            )

    # 2. Resume present
    resume_id = app_row.get("resume_id")
    resume = db.get("resumes", resume_id, user_id=uid) if resume_id else None
    if not resume:
        issues.append(
            {
                "code": "missing_resume",
                "field": "resume_id",
                "message": "Attach a resume before submitting this application.",
            }
        )

    # 3. Cover letter approved when review is required
    cl_id = app_row.get("cover_letter_id")
    if auto_settings.get("require_cover_letter_review", True) and cl_id:
        cl = db.get("cover_letters", cl_id, user_id=uid)
        if cl and cl.get("status") != "approved":
            issues.append(
                {
                    "code": "unapproved_cover_letter",
                    "field": "cover_letter_id",
                    "message": "Review and approve the attached cover letter before submitting.",
                }
            )

    # 4. Application answers complete & verified
    for ans in app_row.get("answers") or []:
        if not isinstance(ans, dict):
            continue
        if ans.get("required", True) is False:
            continue
        q = str(ans.get("question") or "Application question")
        val = str(ans.get("answer") or "").strip()
        src = ans.get("source") or ""
        if not val or src == "missing":
            issues.append(
                {
                    "code": "missing_answer",
                    "field": q,
                    "message": f"Provide and verify an answer for: {q}",
                }
            )
        elif not ans.get("verified"):
            issues.append(
                {
                    "code": "unverified_answer",
                    "field": q,
                    "message": f"Verify your answer for: {q}",
                }
            )

    # 5. Daily cap (user automation setting AND plan applications_per_day)
    user_cap = int(auto_settings.get("daily_application_cap") or 0)
    plan_cap = plans.limit(user, "applications_per_day")
    effective_cap = min(user_cap, plan_cap)
    submitted_today = count_submitted_today(db, uid)
    if submitted_today >= effective_cap:
        issues.append(
            {
                "code": "daily_cap",
                "message": f"Daily application cap reached ({submitted_today}/{effective_cap}).",
            }
        )

    # 6. Auto-only gates
    if for_auto:
        global_cfg = system.get_global_settings(db)
        if not global_cfg.get("global_auto_apply_enabled", True):
            issues.append(
                {
                    "code": "unsupported_auto",
                    "message": "Automated submission is currently disabled globally by an administrator.",
                }
            )
        min_score = int(auto_settings.get("auto_apply_min_score", 88))
        score = int(app_row.get("match_score") or 0)
        if score < min_score:
            issues.append(
                {
                    "code": "low_score",
                    "field": "match_score",
                    "message": f"Match score ({score}) is below the auto-apply threshold ({min_score}).",
                }
            )
        if not submitters.can_auto(db, uid, job, app_row):
            issues.append(
                {
                    "code": "unsupported_auto",
                    "field": "submission_method",
                    "message": "This job cannot be auto-submitted. Use the handoff packet or configure email SMTP / webhook.",
                }
            )

    return issues


# ── Packet & serialization ──────────────────────────────────────────────────
def build_packet(db: Session, user: Dict[str, Any], app_row: Dict[str, Any]) -> Dict[str, Any]:
    uid = user["id"]
    job = db.get("jobs", app_row["job_id"]) if app_row.get("job_id") else None
    resume = db.get("resumes", app_row["resume_id"], user_id=uid) if app_row.get("resume_id") else None
    cl = db.get("cover_letters", app_row["cover_letter_id"], user_id=uid) if app_row.get("cover_letter_id") else None
    profile = profile_svc.get_profile_row(db, uid)

    # Include only verified profile facts in submission packets.
    profile_fields: Dict[str, Any] = {}
    candidate_keys = (
        "full_name",
        "email",
        "phone",
        "location",
        "headline",
        "linkedin_url",
        "github_url",
        "portfolio_url",
        "website",
        "work_authorization",
        "availability",
        "notice_period_days",
        "salary_expectation_min",
        "salary_expectation_max",
        "salary_currency",
    )
    for k in candidate_keys:
        if profile_svc.is_field_verified(profile, k):
            profile_fields[k] = profile.get(k)
    if "full_name" in profile_fields:
        profile_fields["name"] = profile_fields["full_name"]

    apply_url = (job.get("apply_url") or job.get("url")) if job else (app_row.get("job_url") or "")
    job_payload: Dict[str, Any] = (
        {
            "id": job["id"],
            "title": job.get("title") or "",
            "company": job.get("company") or "",
            "url": job.get("url") or "",
            "apply_url": apply_url,
            "apply_email": job.get("apply_email"),
            "apply_method": job.get("apply_method") or "external",
            "source": job.get("source") or "",
            "location": job.get("location") or "",
            "remote_type": job.get("remote_type") or "unknown",
        }
        if job
        else {
            "id": None,
            "title": app_row.get("role_title") or "",
            "company": app_row.get("company") or "",
            "url": app_row.get("job_url") or "",
            "apply_url": apply_url,
            "apply_email": None,
            "apply_method": "manual",
            "source": app_row.get("source") or "manual",
            "location": "",
            "remote_type": "unknown",
        }
    )

    instructions: List[str] = []
    method = app_row.get("submission_method") or "handoff"
    if method == "email" and job_payload.get("apply_email"):
        instructions.append(f"Send your resume and cover letter to {job_payload['apply_email']}.")
    elif method == "webhook":
        instructions.append("Approve to deliver this application packet to your configured webhook endpoint.")
    else:
        if apply_url:
            instructions.append(f"Open the employer application page: {apply_url}")
        instructions.append("Upload your exported resume PDF and copy the verified fields and answers below.")
        if cl:
            instructions.append("Paste the approved cover letter if requested.")
        instructions.append("After submitting, return to CareerBunker and click Mark submitted.")

    return {
        "job": job_payload,
        "resume": (
            {
                "id": resume["id"],
                "title": resume.get("title") or "Resume",
                "download_url": f"/api/resumes/{resume['id']}/export?format=pdf",
            }
            if resume
            else None
        ),
        "cover_letter": (
            {
                "id": cl["id"],
                "title": cl.get("title") or "Cover letter",
                "status": cl.get("status") or "draft",
                "body": cl.get("body") or "",
            }
            if cl
            else None
        ),
        "answers": list(app_row.get("answers") or []),
        "profile_fields": profile_fields,
        "instructions": instructions,
        "apply_url": apply_url,
    }


def serialize_application(db: Session, app_row: Dict[str, Any], detail: bool = False) -> Dict[str, Any]:
    uid = app_row["user_id"]
    out = dict(app_row)
    job = db.get("jobs", app_row["job_id"]) if app_row.get("job_id") else None
    out["job"] = (
        {
            "id": job["id"],
            "title": job.get("title") or "",
            "company": job.get("company") or "",
            "url": job.get("url") or "",
            "apply_url": job.get("apply_url") or job.get("url") or "",
            "apply_email": job.get("apply_email"),
            "apply_method": job.get("apply_method") or "external",
            "source": job.get("source") or "",
            "location": job.get("location") or "",
            "remote_type": job.get("remote_type") or "unknown",
            "company_logo": job.get("company_logo"),
        }
        if job
        else None
    )
    resume = db.get("resumes", app_row["resume_id"], user_id=uid) if app_row.get("resume_id") else None
    out["resume"] = {"id": resume["id"], "title": resume.get("title") or "Resume"} if resume else None
    cl = db.get("cover_letters", app_row["cover_letter_id"], user_id=uid) if app_row.get("cover_letter_id") else None
    out["cover_letter"] = (
        {"id": cl["id"], "title": cl.get("title") or "Cover letter", "status": cl.get("status") or "draft"}
        if cl
        else None
    )
    if detail:
        out["events"] = db.find("application_events", {"application_id": app_row["id"], "user_id": uid}, order_by="created_at DESC")
        out["interviews"] = db.find("interviews", {"application_id": app_row["id"], "user_id": uid}, order_by="scheduled_at ASC")
        out["offers"] = db.find("offers", {"application_id": app_row["id"], "user_id": uid}, order_by="created_at DESC")
        user = db.get("users", uid)
        if user:
            out["packet"] = build_packet(db, user, app_row)
    return out


# ── Lifecycle operations ────────────────────────────────────────────────────
def transition(
    db: Session,
    user_id: str,
    app_row: Dict[str, Any],
    to_status: str,
    *,
    actor: str = "user",
    message: str = "",
    extra_updates: Optional[Dict[str, Any]] = None,
    notify_user: bool = True,
) -> Dict[str, Any]:
    if to_status not in VALID_STATUSES:
        raise AppError(f"Invalid application status '{to_status}'.", code="invalid_status")
    from_status = app_row.get("status") or "draft"
    updates: Dict[str, Any] = dict(extra_updates or {})
    if from_status == to_status:
        if updates:
            return db.update("applications", app_row["id"], updates, user_id=user_id) or app_row
        return app_row
    allowed = ALLOWED_TRANSITIONS.get(from_status, frozenset())
    if to_status not in allowed:
        raise Conflict(f"Cannot transition application from '{from_status}' to '{to_status}'.", code="invalid_transition")

    updates["status"] = to_status
    updated = db.update("applications", app_row["id"], updates, user_id=user_id)
    if not updated:
        raise NotFound("Application not found.")

    if to_status == "submitted" and updated.get("user_job_id"):
        db.update("user_jobs", updated["user_job_id"], {"status": "applied"}, user_id=user_id)

    label = f"{updated.get('role_title') or 'Application'} at {updated.get('company') or 'company'}"
    event_msg = message or f"Status changed from {from_status} to {to_status}"
    _record_event(
        db,
        user_id=user_id,
        application_id=updated["id"],
        event_type="submission" if to_status in ("submitted", "failed") else "status_change",
        from_status=from_status,
        to_status=to_status,
        message=event_msg,
        actor=actor,
    )
    activity.record(
        db,
        user_id=user_id,
        actor=actor,
        category="application",
        action=f"status_{to_status}",
        message=f"{label}: {event_msg}",
        level="warning" if to_status == "failed" else "info",
        entity_type="application",
        entity_id=updated["id"],
        data={"from_status": from_status, "to_status": to_status},
    )
    if notify_user and to_status in ("submitted", "failed", "needs_manual_action", "interviewing", "offer", "accepted", "rejected"):
        severity = "success" if to_status in ("submitted", "offer", "accepted") else ("warning" if to_status in ("failed", "needs_manual_action") else "info")
        notifications.notify(
            db,
            user_id,
            kind="offer" if to_status == "offer" else "application_update",
            title=f"{label} — {to_status.replace('_', ' ').title()}",
            body=event_msg,
            link=f"/app/applications/{updated['id']}",
            severity=severity,
            data={"application_id": updated["id"], "status": to_status},
        )
    return updated


def create_application(
    db: Session,
    user: Dict[str, Any],
    user_job_id: Optional[str] = None,
    job_id: Optional[str] = None,
    mode: Optional[str] = None,
    trigger: str = "user",
    resume_id: Optional[str] = None,
    cover_letter_id: Optional[str] = None,
    notes: Optional[str] = None,
    manual_fields: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    uid = user["id"]

    # Manual external application log
    if manual_fields:
        company = (manual_fields.get("company") or "").strip()
        role_title = (manual_fields.get("role_title") or "").strip()
        if not company or not role_title:
            raise AppError("Company and role_title are required to log a manual application.", code="validation_error")
        status = (manual_fields.get("status") or "submitted").strip()
        if status not in VALID_STATUSES:
            raise AppError(f"Invalid application status '{status}'.", code="invalid_status")
        if resume_id and not db.get("resumes", resume_id, user_id=uid):
            raise NotFound("Resume not found.")
        if cover_letter_id and not db.get("cover_letters", cover_letter_id, user_id=uid):
            raise NotFound("Cover letter not found.")
        submitted_at = manual_fields.get("submitted_at")
        if not submitted_at and status in SUBMITTED_STAGES:
            submitted_at = now_iso()
        row = db.insert(
            "applications",
            {
                "user_id": uid,
                "resume_id": resume_id,
                "cover_letter_id": cover_letter_id,
                "company": company[:200],
                "role_title": role_title[:200],
                "job_url": (manual_fields.get("job_url") or "")[:1000],
                "status": status,
                "mode": "manual",
                "submission_method": manual_fields.get("submission_method") or "handoff",
                "source": manual_fields.get("source") or "manual",
                "external_ref": manual_fields.get("external_ref"),
                "submitted_at": submitted_at,
                "salary_expectation": manual_fields.get("salary_expectation"),
                "notes": notes or manual_fields.get("notes") or "",
                "answers": [],
                "verification_issues": [],
            },
        )
        assert row is not None
        _record_event(
            db,
            user_id=uid,
            application_id=row["id"],
            event_type="created",
            to_status=status,
            message=f"External application logged ({company} — {role_title}).",
            actor=trigger,
        )
        activity.record(
            db,
            user_id=uid,
            actor=trigger,
            category="application",
            action="logged_manual",
            message=f"Logged application: {role_title} at {company}",
            entity_type="application",
            entity_id=row["id"],
        )
        return serialize_application(db, row)

    # Job-backed application
    uj: Optional[Dict[str, Any]] = None
    job: Optional[Dict[str, Any]] = None
    if user_job_id:
        uj = db.get("user_jobs", user_job_id, user_id=uid)
        if not uj:
            raise NotFound("Job not found.")
        job = db.get("jobs", uj["job_id"])
    elif job_id:
        uj = db.get("user_jobs", job_id, user_id=uid)
        if uj:
            job = db.get("jobs", uj["job_id"])
        else:
            job = db.get("jobs", job_id)
            if job:
                uj = db.find_one("user_jobs", {"user_id": uid, "job_id": job["id"]})
    else:
        raise AppError("Provide user_job_id, job_id, or manual application details (company, role_title).", code="validation_error")

    if not job:
        raise NotFound("Job not found.")

    if resume_id:
        if not db.get("resumes", resume_id, user_id=uid):
            raise NotFound("Resume not found.")
    else:
        default_resume = _get_default_resume(db, uid)
        resume_id = default_resume["id"] if default_resume else None

    auto_settings = notifications.get_automation_settings(db, uid)
    if cover_letter_id:
        if not db.get("cover_letters", cover_letter_id, user_id=uid):
            raise NotFound("Cover letter not found.")
    elif auto_settings.get("auto_generate_cover_letters"):
        cl_row = _maybe_generate_cover_letter(db, user, job, resume_id)
        if cl_row:
            cover_letter_id = cl_row["id"]

    chosen_mode = (mode or auto_settings.get("apply_mode") or "approval").strip().lower()
    if chosen_mode not in ("manual", "approval", "auto"):
        chosen_mode = "approval"
    method = submitters.pick_method(db, uid, job)
    mapped_answers = map_answers(db, uid, job)

    row = db.insert(
        "applications",
        {
            "user_id": uid,
            "job_id": job["id"],
            "user_job_id": uj["id"] if uj else None,
            "resume_id": resume_id,
            "cover_letter_id": cover_letter_id,
            "company": (job.get("company") or "")[:200],
            "role_title": (job.get("title") or "")[:200],
            "job_url": (job.get("apply_url") or job.get("url") or "")[:1000],
            "status": "draft",
            "mode": chosen_mode,
            "submission_method": method,
            "answers": mapped_answers,
            "verification_issues": [],
            "match_score": uj.get("match_score") if uj else None,
            "source": job.get("source") or "",
            "notes": notes or "",
        },
    )
    assert row is not None

    issues = verification_issues(db, user, row, for_auto=False)
    next_status = "needs_manual_action" if issues else "pending_approval"
    row = db.update("applications", row["id"], {"verification_issues": issues, "status": next_status}, user_id=uid) or row

    if uj and uj.get("status") in ("new", "viewed", "saved", "shortlisted"):
        db.update("user_jobs", uj["id"], {"status": "queued"}, user_id=uid)

    _record_event(
        db,
        user_id=uid,
        application_id=row["id"],
        event_type="created",
        from_status="draft",
        to_status=next_status,
        message=(
            f"Prepared with {len(issues)} verification issue(s)."
            if issues
            else "Prepared and ready for approval."
        ),
        actor=trigger,
        data={"issues_count": len(issues), "submission_method": method},
    )
    activity.record(
        db,
        user_id=uid,
        actor=trigger,
        category="application",
        action="created",
        message=f"Queued application: {row['role_title']} at {row['company']} ({next_status})",
        entity_type="application",
        entity_id=row["id"],
    )
    return serialize_application(db, row)


def submit(db: Session, app_row: Dict[str, Any]) -> Dict[str, Any]:
    """Run final verification gate and submit via the configured adapter."""
    uid = app_row["user_id"]
    user = db.get("users", uid)
    if not user or not user.get("is_active"):
        return app_row
    job = db.get("jobs", app_row["job_id"]) if app_row.get("job_id") else None
    for_auto = app_row.get("mode") == "auto"

    issues = verification_issues(db, user, app_row, for_auto=for_auto)
    if issues:
        msg = f"Submission blocked by verification gate ({len(issues)} issue(s))."
        return transition(
            db,
            uid,
            app_row,
            "needs_manual_action",
            actor="worker",
            message=msg,
            extra_updates={"verification_issues": issues, "last_error": msg},
        )

    adapter = submitters.get_submitter(app_row.get("submission_method") or "handoff")
    if adapter.key == "handoff":
        return transition(
            db,
            uid,
            app_row,
            "needs_manual_action",
            actor="worker",
            message="Application packet is ready. Open the employer link to submit manually, then mark submitted.",
            extra_updates={"verification_issues": []},
        )

    if not adapter.can_auto(db, uid, job, app_row):
        issue = {
            "code": "unsupported_auto",
            "field": "submission_method",
            "message": f"Method '{adapter.key}' is not configured or not permitted for this job.",
        }
        return transition(
            db,
            uid,
            app_row,
            "needs_manual_action",
            actor="worker",
            message=issue["message"],
            extra_updates={"verification_issues": [issue], "last_error": issue["message"]},
        )

    packet = build_packet(db, user, app_row)
    resume_bytes, resume_ext, resume_ctype = _export_resume_bytes(db, uid, app_row.get("resume_id"))
    attempts = int(app_row.get("attempts") or 0) + 1
    db.update("applications", app_row["id"], {"attempts": attempts}, user_id=uid)

    result = adapter.submit(
        db,
        user,
        app_row,
        job,
        packet,
        resume_bytes=resume_bytes,
        resume_ext=resume_ext,
        resume_ctype=resume_ctype,
    )
    if result.get("ok") and result.get("status") == "submitted":
        return transition(
            db,
            uid,
            app_row,
            "submitted",
            actor="worker",
            message=result.get("message") or f"Submitted via {adapter.key}.",
            extra_updates={
                "submitted_at": now_iso(),
                "external_ref": result.get("external_ref"),
                "last_error": "",
                "verification_issues": [],
            },
        )
    if result.get("status") == "needs_manual_action":
        return transition(
            db,
            uid,
            app_row,
            "needs_manual_action",
            actor="worker",
            message=result.get("message") or "Manual action required.",
        )

    err = (result.get("error") or result.get("message") or "Submission failed")[:1000]
    return transition(
        db,
        uid,
        app_row,
        "failed",
        actor="worker",
        message=result.get("message") or err,
        extra_updates={"last_error": err},
    )


def recheck_application(db: Session, user: Dict[str, Any], app_row: Dict[str, Any]) -> Dict[str, Any]:
    """Re-sync missing/unverified answers from library & profile, then rerun verification gate."""
    uid = user["id"]
    job = db.get("jobs", app_row["job_id"]) if app_row.get("job_id") else None
    existing_answers = list(app_row.get("answers") or [])
    fresh_answers = map_answers(db, uid, job)
    fresh_by_q = {(a.get("question") or "").strip().lower(): a for a in fresh_answers}

    merged: List[Dict[str, Any]] = []
    seen_q: set[str] = set()
    for ans in existing_answers:
        if not isinstance(ans, dict):
            continue
        qk = str(ans.get("question") or "").strip().lower()
        seen_q.add(qk)
        # Preserve verified or manually supplied answers on the application.
        if ans.get("verified") or ans.get("source") == "manual":
            merged.append(ans)
            continue
        replacement = fresh_by_q.get(qk)
        if replacement and (replacement.get("verified") or (replacement.get("answer") or "").strip()):
            merged.append(replacement)
        else:
            merged.append(ans)
    for fa in fresh_answers:
        qk = str(fa.get("question") or "").strip().lower()
        if qk and qk not in seen_q:
            merged.append(fa)

    # Refresh submission method only if not explicitly submitted yet.
    updates: Dict[str, Any] = {"answers": merged}
    if app_row.get("status") in QUEUE_STATUSES and job:
        updates["submission_method"] = submitters.pick_method(db, uid, job)

    temp = dict(app_row)
    temp.update(updates)
    issues = verification_issues(db, user, temp, for_auto=False)
    updates["verification_issues"] = issues

    cur_status = app_row.get("status") or "draft"
    if cur_status in ("draft", "needs_manual_action") and not issues:
        updated = transition(
            db,
            uid,
            app_row,
            "pending_approval",
            actor="user",
            message="All verification checks passed; ready for approval.",
            extra_updates=updates,
            notify_user=False,
        )
    elif cur_status == "pending_approval" and issues:
        updated = transition(
            db,
            uid,
            app_row,
            "needs_manual_action",
            actor="user",
            message=f"{len(issues)} verification issue(s) need attention.",
            extra_updates=updates,
            notify_user=False,
        )
    else:
        updated = db.update("applications", app_row["id"], updates, user_id=uid) or app_row
    return updated


# ── Background tasks ────────────────────────────────────────────────────────
@task("apply.auto_queue")
def task_auto_queue(payload: Dict[str, Any], ctx) -> None:
    user_id = payload.get("user_id") or ctx.user_id
    if not user_id:
        return
    trigger = payload.get("trigger") or "schedule"
    with session_scope() as db:
        user = db.get("users", user_id)
        if not user or not user.get("is_active"):
            return
        run = db.insert("automation_runs", {"user_id": user_id, "kind": "apply", "trigger": trigger, "status": "running"})
        started = utcnow()
        try:
            auto_settings = notifications.get_automation_settings(db, user_id)
            pause_until = auto_settings.get("pause_until")
            if pause_until and pause_until > now_iso():
                db.update(
                    "automation_runs",
                    run["id"],
                    {"status": "succeeded", "finished_at": now_iso(), "stats": {"skipped": "paused"}},
                )
                return
            apply_mode = (auto_settings.get("apply_mode") or "approval").lower()
            if apply_mode == "off":
                db.update(
                    "automation_runs",
                    run["id"],
                    {"status": "succeeded", "finished_at": now_iso(), "stats": {"skipped": "apply_mode_off"}},
                )
                return

            user_cap = int(auto_settings.get("daily_application_cap") or 0)
            plan_cap = plans.limit(user, "applications_per_day")
            effective_cap = min(user_cap, plan_cap)
            submitted_today = count_submitted_today(db, user_id)
            in_flight = int(
                db.scalar(
                    "SELECT COUNT(*) FROM applications WHERE user_id = ? AND status = 'approved'",
                    [user_id],
                )
                or 0
            )
            remaining = max(0, effective_cap - (submitted_today + in_flight))
            if remaining <= 0:
                db.update(
                    "automation_runs",
                    run["id"],
                    {"status": "succeeded", "finished_at": now_iso(), "stats": {"queued": 0, "auto_approved": 0, "skipped_cap": True}},
                )
                return

            min_score = int(auto_settings.get("auto_queue_min_score") or 75)
            candidates = db.all(
                "SELECT uj.* FROM user_jobs uj "
                "WHERE uj.user_id = ? AND uj.status IN ('new', 'viewed') AND uj.match_score >= ? "
                "AND NOT EXISTS (SELECT 1 FROM applications a WHERE a.user_id = uj.user_id AND a.job_id = uj.job_id) "
                "ORDER BY uj.match_score DESC, uj.created_at DESC LIMIT ?",
                [user_id, min_score, remaining],
            )
            global_cfg = system.get_global_settings(db)
            global_auto_ok = bool(global_cfg.get("global_auto_apply_enabled", True))

            queued = 0
            auto_approved = 0
            needs_review = 0
            for uj in candidates:
                created = create_application(db, user, user_job_id=uj["id"], mode=apply_mode, trigger="automation")
                app_row = db.get("applications", created["id"], user_id=user_id)
                if not app_row:
                    continue
                queued += 1
                if apply_mode == "auto" and global_auto_ok and (submitted_today + in_flight + auto_approved) < effective_cap:
                    auto_issues = verification_issues(db, user, app_row, for_auto=True)
                    if not auto_issues:
                        transition(
                            db,
                            user_id,
                            app_row,
                            "approved",
                            actor="automation",
                            message="Auto-approved: all verification gates passed.",
                            extra_updates={"approved_at": now_iso(), "verification_issues": []},
                            notify_user=False,
                        )
                        enqueue(db, "apply.process", {"application_id": app_row["id"]}, user_id=user_id, priority=15, dedupe_key=f"apply.process:{app_row['id']}")
                        auto_approved += 1
                        continue
                    db.update("applications", app_row["id"], {"verification_issues": auto_issues}, user_id=user_id)
                needs_review += 1
                notifications.notify(
                    db,
                    user_id,
                    kind="application_update",
                    title=f"Application ready for review: {app_row.get('role_title') or 'Job'}",
                    body=f"Queued for {app_row.get('company') or 'employer'} (match {app_row.get('match_score') or 0}%).",
                    link=f"/app/applications/{app_row['id']}",
                    severity="info",
                    data={"application_id": app_row["id"]},
                )

            dur_ms = int((utcnow() - started).total_seconds() * 1000)
            db.update(
                "automation_runs",
                run["id"],
                {
                    "status": "succeeded",
                    "finished_at": now_iso(),
                    "duration_ms": dur_ms,
                    "stats": {"queued": queued, "auto_approved": auto_approved, "needs_review": needs_review},
                },
            )
        except Exception as exc:
            dur_ms = int((utcnow() - started).total_seconds() * 1000)
            db.update(
                "automation_runs",
                run["id"],
                {"status": "failed", "finished_at": now_iso(), "duration_ms": dur_ms, "error": str(exc)[:1000]},
            )
            raise


@task("apply.process")
def task_process_application(payload: Dict[str, Any], ctx) -> None:
    app_id = payload.get("application_id")
    if not app_id:
        return
    with session_scope() as db:
        app_row = db.get("applications", app_id)
        if not app_row:
            return
        if app_row.get("status") != "approved":
            return
        submit(db, app_row)
