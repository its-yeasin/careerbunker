"""Resume builder, tailoring, ATS checking, and plan-limit helpers."""
from __future__ import annotations

import copy
import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.errors import PlanLimitExceeded
from app.db import Session
from app.services import activity, ai, keywords, plans
from app.services.keywords import extract_keywords  # re-exported per contract

log = logging.getLogger(__name__)

TEMPLATES: List[Dict[str, str]] = [
    {
        "key": "bunker",
        "name": "Bunker",
        "description": "Modern single-column ATS layout with crisp slate typography and teal accent rules.",
    },
    {
        "key": "classic",
        "name": "Classic",
        "description": "Traditional centered-header executive layout with generous margins and balanced hierarchy.",
    },
    {
        "key": "compact",
        "name": "Compact",
        "description": "High-density single-page layout with tighter margins and crisp inline spacing.",
    },
]
TEMPLATE_KEYS = {t["key"] for t in TEMPLATES}
DEFAULT_SECTIONS_ORDER = ["summary", "skills", "experience", "projects", "education", "certifications"]
_CAT_ORDER = ["language", "framework", "database", "cloud", "tool", "technical", "domain", "soft"]


def empty_content() -> Dict[str, Any]:
    return {
        "basics": {
            "name": "",
            "headline": "",
            "email": "",
            "phone": "",
            "location": "",
            "website": "",
            "linkedin": "",
            "github": "",
        },
        "summary": "",
        "skills": [],
        "experience": [],
        "education": [],
        "projects": [],
        "certifications": [],
        "sections_order": list(DEFAULT_SECTIONS_ORDER),
        "hidden_sections": [],
    }


def _short_date(val: Any) -> str:
    s = str(val or "").strip()
    if not s:
        return ""
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
        return s[:7]
    return s


def build_content_from_profile(full_profile: Dict[str, Any]) -> Dict[str, Any]:
    """Convert ``profile.get_full_profile`` shape into ``ResumeContent`` (docs/API.md)."""
    p = full_profile.get("profile") or {}
    content = empty_content()
    content["basics"] = {
        "name": str(p.get("full_name") or "").strip(),
        "headline": str(p.get("headline") or "").strip(),
        "email": str(p.get("email") or "").strip(),
        "phone": str(p.get("phone") or "").strip(),
        "location": str(p.get("location") or "").strip(),
        "website": str(p.get("website") or p.get("portfolio_url") or "").strip(),
        "linkedin": str(p.get("linkedin_url") or "").strip(),
        "github": str(p.get("github_url") or "").strip(),
    }
    content["summary"] = str(p.get("summary") or "").strip()

    # Group skills by category in canonical order
    grouped: Dict[str, List[str]] = {}
    seen_skill = set()
    for sk in full_profile.get("skills") or []:
        name = str(sk.get("name") or "").strip()
        if not name or name.lower() in seen_skill:
            continue
        seen_skill.add(name.lower())
        cat = str(sk.get("category") or keywords.guess_category(name) or "technical").strip().lower()
        grouped.setdefault(cat, []).append(name)

    ordered_cats = [c for c in _CAT_ORDER if c in grouped] + [c for c in grouped if c not in _CAT_ORDER]
    content["skills"] = [
        {"group": keywords.CATEGORY_LABELS.get(c, c.title()), "items": grouped[c]}
        for c in ordered_cats
    ]

    for exp in full_profile.get("experiences") or []:
        bullets = [str(h).strip() for h in (exp.get("highlights") or []) if str(h).strip()]
        if not bullets and exp.get("description"):
            bullets = [ln.strip(" •-*") for ln in str(exp["description"]).splitlines() if ln.strip()]
        content["experience"].append(
            {
                "company": str(exp.get("company") or "").strip(),
                "title": str(exp.get("title") or "").strip(),
                "location": str(exp.get("location") or "").strip(),
                "start": _short_date(exp.get("start_date")),
                "end": "" if exp.get("is_current") else _short_date(exp.get("end_date")),
                "current": bool(exp.get("is_current")),
                "bullets": bullets,
            }
        )

    for ed in full_profile.get("educations") or []:
        content["education"].append(
            {
                "institution": str(ed.get("institution") or "").strip(),
                "degree": str(ed.get("degree") or "").strip(),
                "field": str(ed.get("field_of_study") or "").strip(),
                "start": _short_date(ed.get("start_date")),
                "end": _short_date(ed.get("end_date")),
                "grade": str(ed.get("grade") or "").strip(),
            }
        )

    for proj in full_profile.get("projects") or []:
        desc = str(proj.get("description") or "").strip()
        content["projects"].append(
            {
                "name": str(proj.get("name") or "").strip(),
                "url": str(proj.get("url") or "").strip(),
                "description": desc,
                "bullets": [],
                "technologies": [str(t).strip() for t in (proj.get("technologies") or []) if str(t).strip()],
            }
        )

    for cert in full_profile.get("certifications") or []:
        content["certifications"].append(
            {
                "name": str(cert.get("name") or "").strip(),
                "issuer": str(cert.get("issuer") or "").strip(),
                "date": _short_date(cert.get("issued_date")),
            }
        )

    return content


def normalize_content(raw: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    base = empty_content()
    if not isinstance(raw, dict):
        return base
    if isinstance(raw.get("basics"), dict):
        for k in base["basics"]:
            if k in raw["basics"]:
                base["basics"][k] = str(raw["basics"][k] or "").strip()
    base["summary"] = str(raw.get("summary") or "").strip()
    for list_key in ("skills", "experience", "education", "projects", "certifications"):
        val = raw.get(list_key)
        if isinstance(val, list):
            base[list_key] = val
    if isinstance(raw.get("sections_order"), list) and raw["sections_order"]:
        base["sections_order"] = [str(s) for s in raw["sections_order"]]
    if isinstance(raw.get("hidden_sections"), list):
        base["hidden_sections"] = [str(s) for s in raw["hidden_sections"]]
    return base


def get_default_resume(db: Session, user_id: str) -> Optional[Dict[str, Any]]:
    row = db.find_one("resumes", {"user_id": user_id, "is_default": True}, order_by="updated_at DESC")
    if row:
        return row
    return db.find_one("resumes", {"user_id": user_id}, order_by="updated_at DESC")


def check_resume_limit(db: Session, user: Dict[str, Any]) -> None:
    cap = plans.limit(user, "resumes")
    used = db.count("resumes", {"user_id": user["id"]})
    if used >= cap:
        raise PlanLimitExceeded(
            f"Your {plans.plan_for(user)['name']} plan allows up to {cap} resumes. Delete one or upgrade for more.",
            details={"metric": "resumes", "limit": cap, "used": used},
        )


def resolve_job(db: Session, user_id: str, job_or_user_job_id: str) -> Optional[Dict[str, Any]]:
    """Accept either a ``user_jobs.id`` (scoped to ``user_id``) or a ``jobs.id``."""
    if not job_or_user_job_id:
        return None
    uj = db.get("user_jobs", job_or_user_job_id, user_id=user_id)
    if uj:
        return db.get("jobs", uj["job_id"])
    return db.get("jobs", job_or_user_job_id)


def _content_text(content: Dict[str, Any]) -> str:
    parts: List[str] = []
    basics = content.get("basics") or {}
    parts.extend(str(basics.get(k) or "") for k in ("name", "headline", "location"))
    parts.append(str(content.get("summary") or ""))
    for g in content.get("skills") or []:
        parts.extend(str(x) for x in (g.get("items") or []))
    for e in content.get("experience") or []:
        parts.extend([str(e.get("title") or ""), str(e.get("company") or "")])
        parts.extend(str(b) for b in (e.get("bullets") or []))
    for p in content.get("projects") or []:
        parts.extend([str(p.get("name") or ""), str(p.get("description") or "")])
        parts.extend(str(b) for b in (p.get("bullets") or []))
        parts.extend(str(t) for t in (p.get("technologies") or []))
    for ed in content.get("education") or []:
        parts.extend([str(ed.get("degree") or ""), str(ed.get("field") or ""), str(ed.get("institution") or "")])
    for c in content.get("certifications") or []:
        parts.extend([str(c.get("name") or ""), str(c.get("issuer") or "")])
    return "\n".join(parts)


def _job_text(job_row: Dict[str, Any]) -> str:
    tags = job_row.get("tags") or []
    tags_s = ", ".join(str(t) for t in tags) if isinstance(tags, list) else str(tags)
    return "\n".join([
        str(job_row.get("title") or ""),
        tags_s,
        str(job_row.get("description") or ""),
    ])


def _tokenize_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9+#.]{2,}", (text or "").lower()) if len(w) >= 2}


def _skill_set_from_content(content: Dict[str, Any]) -> set[str]:
    out = set()
    for g in content.get("skills") or []:
        for item in g.get("items") or []:
            c = keywords.canonical_skill(str(item)).lower()
            if c:
                out.add(c)
    for kw in extract_keywords(_content_text(content)):
        out.add(kw.lower())
    return out


def ats_check(content: Dict[str, Any], job_row: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Evaluate ATS readiness and optional keyword coverage against ``job_row``."""
    content = normalize_content(content)
    basics = content.get("basics") or {}
    checks: List[Dict[str, Any]] = []
    score = 0
    max_score = 0

    def _add(key: str, label: str, status: str, detail: str, weight: int, earned: int) -> None:
        nonlocal score, max_score
        checks.append({"key": key, "label": label, "status": status, "detail": detail})
        max_score += weight
        score += earned

    # 1. Contact info
    req = [k for k in ("name", "email", "phone", "location") if basics.get(k)]
    if len(req) == 4:
        _add("contact_info", "Contact details", "pass", "Name, email, phone, and location are all present.", 15, 15)
    elif basics.get("name") and basics.get("email"):
        missing = [k for k in ("name", "email", "phone", "location") if not basics.get(k)]
        _add("contact_info", "Contact details", "warn", f"Missing recommended fields: {', '.join(missing)}.", 15, 9)
    else:
        _add("contact_info", "Contact details", "fail", "Add at least your full name and email address.", 15, 2)

    # 2. Summary
    summary = str(content.get("summary") or "").strip()
    if 60 <= len(summary) <= 650:
        _add("summary", "Professional summary", "pass", f"Concise summary ({len(summary)} chars).", 10, 10)
    elif summary:
        _add("summary", "Professional summary", "warn", f"Summary length is {len(summary)} chars (aim for 60–650 chars).", 10, 6)
    else:
        _add("summary", "Professional summary", "fail", "Add a short summary tailored to your target role.", 10, 0)

    # 3. Experience & bullets
    exps = content.get("experience") or []
    total_bullets = sum(len([b for b in (e.get("bullets") or []) if str(b).strip()]) for e in exps)
    if exps and total_bullets >= 3:
        _add("experience", "Work experience", "pass", f"{len(exps)} role(s) with {total_bullets} bullet point(s).", 20, 20)
    elif exps:
        _add("experience", "Work experience", "warn", "Add concise achievement bullets to each experience entry.", 20, 11)
    else:
        _add("experience", "Work experience", "fail", "No experience entries found.", 20, 0)

    # 4. Quantified impact metrics
    metric_hits = 0
    for e in exps:
        for b in e.get("bullets") or []:
            if re.search(r"(?:\d+%|\$\d+|\b\d+\s*(?:x|k|m|b|ms|sec|s|hrs?|hours?|days?|users?|customers?|engineers?|team)\b)", str(b), re.I):
                metric_hits += 1
    if metric_hits >= 2:
        _add("metrics", "Measurable impact", "pass", f"Found {metric_hits} bullet(s) with quantified results.", 10, 10)
    elif metric_hits == 1:
        _add("metrics", "Measurable impact", "warn", "Include metrics in more bullets to highlight impact.", 10, 6)
    else:
        _add("metrics", "Measurable impact", "warn", "Consider quantifying outcomes where true (e.g., %, time saved, scale).", 10, 2)

    # 5. Skills
    all_skills = [str(i).strip() for g in (content.get("skills") or []) for i in (g.get("items") or []) if str(i).strip()]
    if len(all_skills) >= 6:
        _add("skills", "Skills coverage", "pass", f"{len(all_skills)} skills listed across {len(content.get('skills') or [])} group(s).", 15, 15)
    elif all_skills:
        _add("skills", "Skills coverage", "warn", f"Only {len(all_skills)} skill(s) listed (aim for 6+ relevant skills).", 15, 8)
    else:
        _add("skills", "Skills coverage", "fail", "No skills listed.", 15, 0)

    # 6. Education
    if content.get("education"):
        _add("education", "Education", "pass", f"{len(content['education'])} education entry(ies) listed.", 5, 5)
    else:
        _add("education", "Education", "warn", "Education section is empty.", 5, 2)

    # 7. Section visibility
    hidden = set(content.get("hidden_sections") or [])
    if not (hidden & {"experience", "skills"}):
        _add("sections", "ATS section structure", "pass", "Core sections are visible in standard single-column order.", 5, 5)
    else:
        _add("sections", "ATS section structure", "warn", "Core sections (experience/skills) are currently hidden.", 5, 2)

    # 8. Word count length
    words = len(_content_text(content).split())
    if 180 <= words <= 1150:
        _add("length", "Document length", "pass", f"Approximately {words} words (good ATS length).", 10, 10)
    elif 80 <= words < 180 or 1150 < words <= 1600:
        _add("length", "Document length", "warn", f"Approximately {words} words (typical sweet spot is 250–1,000 words).", 10, 6)
    else:
        _add("length", "Document length", "warn", f"Approximately {words} words.", 10, 3)

    # 9. Job keyword alignment
    matched: List[str] = []
    missing: List[str] = []
    if job_row:
        j_kws = extract_keywords(_job_text(job_row))
        res_skill_set = _skill_set_from_content(content)
        res_text_low = _content_text(content).lower()
        for kw in j_kws:
            if kw.lower() in res_skill_set or re.search(rf"(?<![\w]){re.escape(kw.lower())}(?![\w])", res_text_low):
                matched.append(kw)
            else:
                missing.append(kw)
        if j_kws:
            ratio = len(matched) / len(j_kws)
            earned = int(round(20 * ratio))
            status = "pass" if ratio >= 0.7 else ("warn" if ratio >= 0.4 else "fail")
            _add(
                "keywords",
                "Job keyword match",
                status,
                f"Matched {len(matched)} of {len(j_kws)} extracted job keywords ({int(round(ratio * 100))}%).",
                20,
                earned,
            )
        else:
            _add("keywords", "Job keyword match", "pass", "No specific technical keywords extracted from the job description.", 20, 16)

    final_score = int(round(100 * score / max_score)) if max_score else 0
    return {
        "score": max(0, min(100, final_score)),
        "checks": checks,
        "keywords": {"matched": matched, "missing": missing},
    }


def tailor_resume(
    db: Session,
    user: Dict[str, Any],
    resume_row: Dict[str, Any],
    job_row: Dict[str, Any],
) -> Tuple[Dict[str, Any], List[str]]:
    """Create a new tailored resume row by reordering existing facts only.

    Never invents employers, titles, dates, degrees, metrics, or skills.
    """
    check_resume_limit(db, user)

    content = normalize_content(copy.deepcopy(resume_row.get("content") or {}))
    j_txt = _job_text(job_row)
    j_kws = extract_keywords(j_txt)
    j_kw_low = {k.lower() for k in j_kws}
    j_words = _tokenize_words(j_txt)
    changes: List[str] = []

    # 1. Reorder existing skills by job keyword overlap (never adding new skills)
    matched_skills: List[str] = []
    if content.get("skills"):
        new_groups: List[Tuple[int, int, Dict[str, Any]]] = []
        reordered_any = False
        for g_idx, g in enumerate(content["skills"]):
            items = [str(i).strip() for i in (g.get("items") or []) if str(i).strip()]
            scored_items = []
            for idx, item in enumerate(items):
                canon = keywords.canonical_skill(item).lower()
                is_hit = 1 if (canon in j_kw_low or item.lower() in j_kw_low) else 0
                if is_hit:
                    matched_skills.append(item)
                scored_items.append((-is_hit, idx, item))
            scored_items.sort()
            new_items = [x[2] for x in scored_items]
            if new_items != items:
                reordered_any = True
            hits_in_group = sum(1 for x in scored_items if x[0] == -1)
            new_groups.append((-hits_in_group, g_idx, {"group": g.get("group") or "Skills", "items": new_items}))
        new_groups.sort()
        old_group_names = [g.get("group") for g in content["skills"]]
        content["skills"] = [x[2] for x in new_groups]
        if [g.get("group") for g in content["skills"]] != old_group_names:
            reordered_any = True
        if matched_skills:
            sample = ", ".join(matched_skills[:6])
            suffix = f" ({sample})" if sample else ""
            if reordered_any:
                changes.append(f"Prioritized {len(matched_skills)} matching existing skill(s){suffix} first.")
            else:
                changes.append(f"Existing skills already align with {len(matched_skills)} job keyword(s){suffix}.")

    # 2. Reorder existing experience bullets by job keyword & token overlap
    roles_reordered = 0
    for exp in content.get("experience") or []:
        bullets = [str(b).strip() for b in (exp.get("bullets") or []) if str(b).strip()]
        if len(bullets) <= 1:
            continue
        scored = []
        for idx, b in enumerate(bullets):
            b_kws = {k.lower() for k in extract_keywords(b)}
            kw_hits = len(b_kws & j_kw_low)
            word_hits = len(_tokenize_words(b) & j_words)
            scored.append((-(kw_hits * 3 + word_hits), idx, b))
        scored.sort()
        new_bullets = [x[2] for x in scored]
        if new_bullets != bullets:
            exp["bullets"] = new_bullets
            roles_reordered += 1
    if roles_reordered:
        changes.append(f"Reordered existing bullets in {roles_reordered} experience role(s) by relevance to the job.")

    # 3. Reorder existing projects by keyword relevance
    projs = content.get("projects") or []
    if len(projs) > 1:
        scored_p = []
        for idx, p in enumerate(projs):
            p_txt = " ".join([
                str(p.get("name") or ""),
                str(p.get("description") or ""),
                " ".join(str(t) for t in (p.get("technologies") or [])),
            ])
            p_kws = {k.lower() for k in extract_keywords(p_txt)}
            overlap = len(p_kws & j_kw_low) * 3 + len(_tokenize_words(p_txt) & j_words)
            scored_p.append((-overlap, idx, p))
        scored_p.sort()
        reordered_p = [x[2] for x in scored_p]
        if reordered_p != projs:
            content["projects"] = reordered_p
            changes.append("Reordered existing projects to surface the most relevant work first.")

    # 4. Optional grounded AI summary rewrite (strictly facts from existing resume)
    if ai.available() and (content.get("summary") or content.get("experience")):
        cap = plans.limit(user, "ai_generations_per_day")
        used = plans.usage(db, user["id"], "ai_generations", "day")
        if used < cap:
            prompt = (
                "Rewrite ONLY the 2-3 sentence professional summary of this resume to emphasize relevance to the target job.\n"
                "HARD RULES: Use ONLY facts explicitly present in the resume JSON below. Never add skills, employers, titles, "
                "dates, degrees, or numbers not already in the resume. Output plain text only (no quotes or heading).\n\n"
                f"Target job title: {job_row.get('title') or ''}\n"
                f"Company: {job_row.get('company') or ''}\n"
                f"Matching keywords already in resume: {', '.join(matched_skills[:10])}\n"
                f"Resume JSON:\n{content}\n"
            )
            try:
                rewritten = ai.complete(prompt, max_tokens=220, temperature=0.2).strip()
                if rewritten and len(rewritten) >= 25:
                    plans.consume(db, user, "ai_generations", "ai_generations_per_day", 1)
                    content["summary"] = rewritten[:700]
                    changes.append("Rewrote summary from existing resume facts using AI.")
            except (ai.AIError, PlanLimitExceeded) as exc:
                log.warning("AI summary rewrite skipped during tailor: %s", exc)

    if not changes:
        changes.append("Copied resume without altering existing facts; no higher-relevance reorderings were found.")

    report = ats_check(content, job_row)
    company = str(job_row.get("company") or "").strip()
    role_title = str(job_row.get("title") or "").strip()
    suffix = company or role_title or "Tailored"
    new_title = f"{resume_row['title']} — {suffix}"[:120]

    new_row = db.insert(
        "resumes",
        {
            "user_id": user["id"],
            "title": new_title,
            "target_role": role_title or resume_row.get("target_role") or "",
            "template": resume_row.get("template") if resume_row.get("template") in TEMPLATE_KEYS else "bunker",
            "is_default": False,
            "content": content,
            "source_file_id": resume_row.get("source_file_id"),
            "job_id": job_row["id"],
            "ats_score": report["score"],
            "ats_report": report,
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="resume_tailored",
        message=f"Tailored resume '{new_title}' (ATS {report['score']})",
        entity_type="resume",
        entity_id=new_row["id"],
        data={"source_resume_id": resume_row["id"], "job_id": job_row["id"], "changes": changes},
    )
    return new_row, changes
