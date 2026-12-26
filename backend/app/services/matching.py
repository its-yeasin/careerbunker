"""Job matching engine (deterministic local scorer + optional grounded AI refinement)."""
from __future__ import annotations

import logging
import re
import time
from typing import Any, Dict, List, Optional, Sequence, Tuple

from app.db import Session, now_iso, parse_dt, session_scope, utcnow
from app.integrations.normalize import extract_seniority
from app.services import activity, ai, keywords, notifications, profile as profile_svc
from app.workers.queue import enqueue, task

log = logging.getLogger(__name__)

_SENIORITY_ORDER = {
    "intern": 0,
    "entry": 1,
    "mid": 2,
    "senior": 3,
    "lead": 4,
    "staff": 4,
    "manager": 4,
    "principal": 5,
    "director": 5,
    "executive": 6,
}

_STOP_WORDS = {
    "a", "an", "the", "and", "or", "of", "for", "in", "to", "with", "at", "on", "by",
    "remote", "hybrid", "onsite", "sr", "jr", "senior", "junior", "lead", "staff", "principal",
}

_WEIGHTS = {
    "skills": 0.30,
    "title": 0.20,
    "seniority": 0.10,
    "location": 0.15,
    "salary": 0.10,
    "recency": 0.05,
    "keywords": 0.10,
}


def _tokens(text: str) -> set[str]:
    return {
        tok
        for tok in re.findall(r"[a-z0-9+#.]+", (text or "").lower())
        if len(tok) > 1 and tok not in _STOP_WORDS
    }


def _candidate_skills(full_profile: Dict[str, Any]) -> Dict[str, str]:
    names = list(profile_svc.skill_names(full_profile))
    prof = full_profile.get("profile") or {}
    text_chunks = [prof.get("headline") or "", prof.get("summary") or ""]
    for exp in full_profile.get("experiences") or []:
        text_chunks.append(exp.get("title") or "")
        text_chunks.append(exp.get("description") or "")
        text_chunks.extend(exp.get("highlights") or [])
    for proj in full_profile.get("projects") or []:
        text_chunks.append(proj.get("description") or "")
        names.extend(proj.get("technologies") or [])
    names.extend(keywords.extract_keywords("\n".join(str(x) for x in text_chunks if x)))
    return keywords.normalize_skill_set(names)


def _infer_candidate_seniority(full_profile: Dict[str, Any], prefs: Dict[str, Any]) -> Optional[int]:
    levels = prefs.get("seniority_levels") or []
    if levels:
        mapped = [_SENIORITY_ORDER[str(l).lower()] for l in levels if str(l).lower() in _SENIORITY_ORDER]
        if mapped:
            return int(round(sum(mapped) / len(mapped)))
    prof = full_profile.get("profile") or {}
    yrs = prof.get("years_experience")
    if yrs is not None:
        try:
            y = float(yrs)
            if y < 1:
                return 0
            if y < 2.5:
                return 1
            if y < 5:
                return 2
            if y < 8:
                return 3
            if y < 12:
                return 4
            return 5
        except (TypeError, ValueError):
            pass
    headline_lvl = extract_seniority(prof.get("headline") or "")
    if headline_lvl and headline_lvl in _SENIORITY_ORDER:
        return _SENIORITY_ORDER[headline_lvl]
    for exp in full_profile.get("experiences") or []:
        lvl = extract_seniority(exp.get("title") or "")
        if lvl and lvl in _SENIORITY_ORDER:
            return _SENIORITY_ORDER[lvl]
    return None


def _score_skills(full_profile: Dict[str, Any], job: Dict[str, Any], reasons: List[str], gaps: List[str]) -> int:
    job_text = "\n".join(
        [
            str(job.get("title") or ""),
            str(job.get("description") or ""),
            " ".join(str(t) for t in (job.get("tags") or [])),
        ]
    )
    job_skills = keywords.normalize_skill_set(keywords.extract_keywords(job_text))
    cand_skills = _candidate_skills(full_profile)
    if not job_skills:
        return 65
    if not cand_skills:
        gaps.append("Add skills to your profile to improve match accuracy")
        return 50
    matched = [display for k, display in job_skills.items() if k in cand_skills]
    missing = [display for k, display in job_skills.items() if k not in cand_skills]
    ratio = len(matched) / max(1, len(job_skills))
    # Slight curve so matching 6 of 8 core requirements scores ~85 rather than 75.
    score = int(round(min(100, (ratio ** 0.78) * 105))) if matched else 12
    if matched:
        top = ", ".join(matched[:5])
        reasons.append(f"Strong skill overlap: {top}")
    if missing:
        gaps.append(f"Not listed in profile: {', '.join(missing[:4])}")
    return max(0, min(100, score))


def _score_title(full_profile: Dict[str, Any], prefs: Dict[str, Any], job: Dict[str, Any], reasons: List[str]) -> int:
    job_title = str(job.get("title") or "").strip()
    job_low = job_title.lower()
    job_toks = _tokens(job_title)
    targets = [str(t).strip() for t in (prefs.get("target_titles") or []) if str(t).strip()]
    if not targets:
        prof = full_profile.get("profile") or {}
        if prof.get("headline"):
            targets.append(str(prof["headline"]))
        for exp in (full_profile.get("experiences") or [])[:2]:
            if exp.get("title"):
                targets.append(str(exp["title"]))
    if not targets or not job_toks:
        return 60
    best = 0
    best_target = ""
    for target in targets:
        t_low = target.lower()
        t_toks = _tokens(target)
        if not t_toks:
            continue
        if t_low in job_low or job_low in t_low:
            val = 96
        else:
            overlap = len(job_toks & t_toks)
            denom = max(1, min(len(job_toks), len(t_toks)))
            val = int(round(100 * overlap / denom))
            if overlap and len(job_toks | t_toks) > 0:
                jaccard = overlap / len(job_toks | t_toks)
                val = int(round(0.65 * val + 0.35 * (100 * jaccard)))
        if val > best:
            best = val
            best_target = target
    if best >= 70 and best_target:
        reasons.append(f"Title aligns with target role ({best_target})")
    return max(10, min(100, best)) if best > 0 else 20


def _score_seniority(full_profile: Dict[str, Any], prefs: Dict[str, Any], job: Dict[str, Any], reasons: List[str], gaps: List[str]) -> int:
    job_lvl_name = (job.get("seniority") or "").lower() or extract_seniority(job.get("title") or "", job.get("description") or "")
    pref_levels = [str(x).lower() for x in (prefs.get("seniority_levels") or []) if str(x).lower() in _SENIORITY_ORDER]
    if not job_lvl_name or job_lvl_name not in _SENIORITY_ORDER:
        return 70
    job_rank = _SENIORITY_ORDER[job_lvl_name]
    if pref_levels:
        if job_lvl_name in pref_levels:
            reasons.append(f"Matches preferred seniority ({job_lvl_name})")
            return 100
        min_diff = min(abs(job_rank - _SENIORITY_ORDER[p]) for p in pref_levels)
    else:
        cand_rank = _infer_candidate_seniority(full_profile, prefs)
        if cand_rank is None:
            return 70
        min_diff = abs(job_rank - cand_rank)
    if min_diff == 0:
        return 100
    if min_diff == 1:
        return 75
    if min_diff == 2:
        gaps.append(f"Seniority mismatch ({job_lvl_name} role)")
        return 45
    gaps.append(f"Seniority gap ({job_lvl_name} role)")
    return 20


def _score_location(prefs: Dict[str, Any], job: Dict[str, Any], reasons: List[str], gaps: List[str]) -> int:
    pref_remote = str(prefs.get("remote_preference") or "remote").lower()
    pref_locs = [str(l).strip().lower() for l in (prefs.get("locations") or []) if str(l).strip()]
    job_remote = str(job.get("remote_type") or "unknown").lower()
    job_loc = str(job.get("location") or "").lower()

    worldwide = any(w in job_loc for w in ("worldwide", "anywhere", "global"))
    loc_match = worldwide or any(p in job_loc for p in pref_locs) if pref_locs else False

    if pref_remote == "any":
        if loc_match or job_remote == "remote":
            reasons.append("Location fits your preferences")
            return 100
        return 80
    if pref_remote == "remote":
        if job_remote == "remote":
            if pref_locs and not worldwide and job_loc and "remote" not in job_loc and not loc_match:
                return 80
            reasons.append("Remote role matches your preference")
            return 100
        if job_remote == "hybrid":
            if loc_match:
                return 70
            gaps.append("Hybrid role (you prefer remote)")
            return 45
        if job_remote == "onsite":
            gaps.append(f"On-site role in {job.get('location') or 'specified location'}")
            return 20
        return 60
    if pref_remote == "hybrid":
        if job_remote == "hybrid":
            return 100 if (loc_match or not pref_locs) else 70
        if job_remote == "remote":
            return 85
        if job_remote == "onsite":
            return 60 if loc_match else 35
        return 65
    if pref_remote == "onsite":
        if job_remote == "onsite":
            return 100 if (loc_match or not pref_locs) else 45
        if job_remote == "hybrid":
            return 80 if (loc_match or not pref_locs) else 50
        if job_remote == "remote":
            return 75
        return 65
    return 65


def _score_salary(full_profile: Dict[str, Any], prefs: Dict[str, Any], job: Dict[str, Any], reasons: List[str], gaps: List[str]) -> int:
    target = prefs.get("min_salary") or (full_profile.get("profile") or {}).get("salary_expectation_min")
    if not target:
        return 70
    try:
        target_i = int(target)
    except (TypeError, ValueError):
        return 70
    smin, smax = job.get("salary_min"), job.get("salary_max")
    if not smin and not smax:
        return 65
    top = int(smax or smin)
    low = int(smin or smax)
    if low >= target_i:
        reasons.append(f"Salary meets target ({job.get('salary_currency') or 'USD'} {low:,}+)")
        return 100
    if top >= target_i:
        reasons.append("Salary range covers your target")
        return 92
    ratio = top / max(1, target_i)
    if ratio >= 0.9:
        return 78
    if ratio >= 0.75:
        gaps.append("Compensation slightly below your minimum target")
        return 55
    gaps.append("Listed salary is below your minimum target")
    return max(15, int(round(ratio * 60)))


def _score_recency(job: Dict[str, Any]) -> int:
    dt = parse_dt(job.get("posted_at")) or parse_dt(job.get("created_at"))
    if not dt:
        return 60
    age_days = (utcnow() - dt).total_seconds() / 86400.0
    if age_days <= 2:
        return 100
    if age_days <= 7:
        return 90
    if age_days <= 14:
        return 75
    if age_days <= 30:
        return 60
    if age_days <= 60:
        return 40
    return 25


def _score_keywords(prefs: Dict[str, Any], job: Dict[str, Any], skills_score: int, reasons: List[str], gaps: List[str]) -> int:
    kws = [str(k).strip() for k in (prefs.get("keywords") or []) if str(k).strip()]
    if not kws:
        return max(40, min(100, skills_score))
    haystack = " ".join(
        [
            str(job.get("title") or ""),
            str(job.get("description") or ""),
            " ".join(str(t) for t in (job.get("tags") or [])),
        ]
    ).lower()
    matched = [k for k in kws if k.lower() in haystack]
    ratio = len(matched) / len(kws)
    if matched:
        reasons.append(f"Matches keywords: {', '.join(matched[:4])}")
    else:
        gaps.append("Missing target keywords from preferences")
    return int(round(min(100, 15 + ratio * 85)))


def score_job(full_profile: Dict[str, Any], prefs: Dict[str, Any], job: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministically score a job against a candidate profile and preferences (0–100)."""
    reasons: List[str] = []
    gaps: List[str] = []
    breakdown = {
        "skills": _score_skills(full_profile, job, reasons, gaps),
        "title": _score_title(full_profile, prefs, job, reasons),
        "seniority": _score_seniority(full_profile, prefs, job, reasons, gaps),
        "location": _score_location(prefs, job, reasons, gaps),
        "salary": _score_salary(full_profile, prefs, job, reasons, gaps),
        "recency": _score_recency(job),
        "keywords": 60,
    }
    breakdown["keywords"] = _score_keywords(prefs, job, breakdown["skills"], reasons, gaps)

    total = sum(breakdown[k] * w for k, w in _WEIGHTS.items())

    company_low = str(job.get("company") or "").lower()
    for pref_c in prefs.get("preferred_companies") or []:
        if pref_c and str(pref_c).strip().lower() in company_low:
            total = min(100, total + 6)
            reasons.insert(0, f"Preferred company ({job.get('company')})")
            break
    for exc_c in prefs.get("excluded_companies") or []:
        if exc_c and str(exc_c).strip().lower() in company_low:
            total = max(0, total - 35)
            gaps.insert(0, f"Excluded company ({job.get('company')})")
            break

    score = int(round(max(0.0, min(100.0, total))))
    summary = (
        f"Strong fit ({score}/100)" if score >= 80
        else f"Good potential fit ({score}/100)" if score >= 65
        else f"Moderate fit ({score}/100)" if score >= 50
        else f"Low fit ({score}/100)"
    )
    if reasons:
        summary += f" — {reasons[0]}."
    elif gaps:
        summary += f" — {gaps[0]}."

    return {
        "score": score,
        "breakdown": breakdown,
        "reasons": reasons[:6],
        "gaps": gaps[:5],
        "engine": "local",
        "summary": summary,
    }


def score_job_with_ai(
    full_profile: Dict[str, Any],
    prefs: Dict[str, Any],
    job: Dict[str, Any],
    *,
    use_ai: bool = True,
) -> Dict[str, Any]:
    """Compute local match score and optionally refine summary/reasons via LLM."""
    result = score_job(full_profile, prefs, job)
    if not use_ai or not ai.available():
        return result
    prof = full_profile.get("profile") or {}
    skills = profile_svc.skill_names(full_profile)[:30]
    prompt = (
        f"Candidate headline: {prof.get('headline') or ''}\n"
        f"Candidate skills: {', '.join(skills)}\n"
        f"Target titles: {', '.join(prefs.get('target_titles') or [])}\n"
        f"Remote preference: {prefs.get('remote_preference')}\n"
        f"Baseline score: {result['score']}/100\n"
        f"Job title: {job.get('title')}\n"
        f"Company: {job.get('company')}\n"
        f"Location: {job.get('location')} ({job.get('remote_type')})\n"
        f"Job description excerpt:\n{(job.get('description') or '')[:2000]}\n\n"
        "Return JSON: {\"score\": 0-100, \"summary\": \"1 sentence\", \"reasons\": [\"...\"], \"gaps\": [\"...\"]}. "
        "Stay grounded strictly in the provided facts."
    )
    try:
        resp = ai.complete_json(prompt, max_tokens=500, temperature=0.2)
    except ai.AIError as exc:
        log.debug("AI matching fallback to local: %s", exc)
        return result
    if not isinstance(resp, dict):
        return result
    try:
        ai_score = int(resp.get("score", result["score"]))
        # Anchor AI score within ±15 points of deterministic baseline for stability.
        lo, hi = max(0, result["score"] - 15), min(100, result["score"] + 15)
        result["score"] = max(lo, min(hi, ai_score))
    except (TypeError, ValueError):
        pass
    if isinstance(resp.get("summary"), str) and resp["summary"].strip():
        result["summary"] = resp["summary"].strip()[:400]
    if isinstance(resp.get("reasons"), list):
        clean_r = [str(r).strip() for r in resp["reasons"] if str(r).strip()][:6]
        if clean_r:
            result["reasons"] = clean_r
    if isinstance(resp.get("gaps"), list):
        clean_g = [str(g).strip() for g in resp["gaps"] if str(g).strip()][:5]
        if clean_g:
            result["gaps"] = clean_g
    result["engine"] = "ai"
    return result


def run_matching_for_user(user_id: str, user_job_ids: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    started = time.perf_counter()
    with session_scope() as db:
        user = db.get("users", user_id)
        if not user or not user["is_active"]:
            return {"scored": 0, "notified": 0}
        run = db.insert(
            "automation_runs",
            {"user_id": user_id, "kind": "matching", "trigger": "event" if user_job_ids else "manual", "status": "running"},
        )
        run_id = run["id"]
        full_profile = profile_svc.get_full_profile(db, user_id)
        prefs = db.find_one("job_preferences", {"user_id": user_id}) or db.insert("job_preferences", {"user_id": user_id})
        auto_cfg = notifications.get_automation_settings(db, user_id)
        use_ai = bool(auto_cfg.get("use_ai_matching", True)) and ai.available()
        notify_threshold = int(auto_cfg.get("notify_min_match_score", 80))

        if user_job_ids:
            placeholders = ", ".join("?" for _ in user_job_ids)
            ujs = db.all(
                f"SELECT * FROM user_jobs WHERE user_id = ? AND id IN ({placeholders})",
                [user_id, *user_job_ids],
            )
        else:
            ujs = db.all(
                "SELECT * FROM user_jobs WHERE user_id = ? AND status NOT IN ('dismissed', 'archived')",
                [user_id],
            )
        job_ids = list({u["job_id"] for u in ujs})
        jobs_map: Dict[str, Dict[str, Any]] = {}
        if job_ids:
            ph = ", ".join("?" for _ in job_ids)
            for j in db.all(f"SELECT * FROM jobs WHERE id IN ({ph})", job_ids):
                jobs_map[j["id"]] = j

    scored_count = 0
    notified_count = 0
    results: List[Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]] = []
    # Cap AI scoring per batch so large imports stay fast.
    ai_budget = 10
    for uj in ujs:
        job = jobs_map.get(uj["job_id"])
        if not job:
            continue
        allow_ai = use_ai and ai_budget > 0
        res = score_job_with_ai(full_profile, prefs, job, use_ai=allow_ai)
        if res.get("engine") == "ai":
            ai_budget -= 1
        results.append((uj, job, res))
        scored_count += 1

    with session_scope() as db:
        auto_cfg = notifications.get_automation_settings(db, user_id)
        for uj, job, res in results:
            update_data: Dict[str, Any] = {
                "match_score": res["score"],
                "match_breakdown": res["breakdown"],
                "match_reasons": res["reasons"],
                "match_gaps": res["gaps"],
                "match_engine": res["engine"],
                "match_summary": res["summary"],
            }
            should_notify = (
                res["score"] >= notify_threshold
                and not uj.get("notified_at")
                and uj.get("status") in ("new", "viewed", "saved", "shortlisted")
            )
            if should_notify:
                notifications.notify(
                    db,
                    user_id,
                    kind="job_match",
                    title=f"{res['score']}% match: {job.get('title')} at {job.get('company') or 'Unknown'}",
                    body=res.get("summary") or "",
                    link=f"/app/jobs/{uj['id']}",
                    severity="info",
                    data={"user_job_id": uj["id"], "job_id": job["id"], "score": res["score"]},
                )
                update_data["notified_at"] = now_iso()
                notified_count += 1
            db.update("user_jobs", uj["id"], update_data, user_id=user_id)

        if auto_cfg.get("apply_mode") in ("approval", "auto") and scored_count > 0:
            enqueue(
                db,
                "apply.auto_queue",
                {"user_id": user_id},
                user_id=user_id,
                priority=60,
                dedupe_key=f"apply.auto_queue:{user_id}",
            )

        elapsed_ms = int((time.perf_counter() - started) * 1000)
        stats = {"scored": scored_count, "notified": notified_count, "ai_used": use_ai}
        db.update(
            "automation_runs",
            run_id,
            {"status": "succeeded", "finished_at": now_iso(), "duration_ms": elapsed_ms, "stats": stats},
        )
        activity.record(
            db,
            user_id=user_id,
            actor="worker",
            category="matching",
            action="scored",
            message=f"Scored {scored_count} job{'s' if scored_count != 1 else ''} ({notified_count} new high-match notification{'s' if notified_count != 1 else ''})",
            run_id=run_id,
            data=stats,
        )
    return {"scored": scored_count, "notified": notified_count}


@task("matching.user")
def matching_user_task(payload: Dict[str, Any], ctx) -> None:
    user_id = payload.get("user_id") or ctx.user_id
    if not user_id:
        return
    run_matching_for_user(user_id, user_job_ids=payload.get("user_job_ids"))
