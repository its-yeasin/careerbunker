"""Cover letter generation (template, grounded AI, or deterministic local fallback).

Grounding rule: cover letters use ONLY verified facts from the candidate's
profile or facts present in the explicitly selected resume.  Generated letters
are always created with ``status="draft"`` for human review.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Tuple

from app.core.errors import PlanLimitExceeded
from app.db import Session
from app.services import activity, ai, keywords, plans, profile as profile_svc

log = logging.getLogger(__name__)

TONES = ("professional", "warm", "confident", "concise")
LENGTHS = ("short", "medium", "long")


def _extract_grounded_facts(
    full_profile: Dict[str, Any],
    resume_row: Optional[Dict[str, Any]],
) -> Dict[str, Any]:
    """Gather ONLY verified profile facts and/or facts from the selected resume."""
    vf = profile_svc.verified_facts(full_profile)
    vp = vf.get("profile") or {}
    facts: Dict[str, Any] = {
        "name": str(vp.get("full_name") or "").strip(),
        "headline": str(vp.get("headline") or "").strip(),
        "summary": str(vp.get("summary") or "").strip(),
        "location": str(vp.get("location") or "").strip(),
        "years_experience": vp.get("years_experience"),
        "skills": [],
        "experiences": [],
        "projects": [],
        "sources": [],
    }
    seen_skills = set()

    def _add_skill(s: str) -> None:
        sk = (s or "").strip()
        if sk and sk.lower() not in seen_skills:
            seen_skills.add(sk.lower())
            facts["skills"].append(sk)

    if vp:
        facts["sources"].append("verified_profile")
    for s in vf.get("skills") or []:
        _add_skill(str(s.get("name") or ""))
    for exp in vf.get("experiences") or []:
        facts["experiences"].append({
            "company": str(exp.get("company") or "").strip(),
            "title": str(exp.get("title") or "").strip(),
            "highlights": [str(h).strip() for h in (exp.get("highlights") or []) if str(h).strip()],
        })
        for t in exp.get("technologies") or []:
            _add_skill(str(t))
    for proj in vf.get("projects") or []:
        facts["projects"].append({
            "name": str(proj.get("name") or "").strip(),
            "description": str(proj.get("description") or "").strip(),
        })
        for t in proj.get("technologies") or []:
            _add_skill(str(t))

    if resume_row and isinstance(resume_row.get("content"), dict):
        facts["sources"].append("resume")
        rc = resume_row["content"]
        rb = rc.get("basics") or {}
        if not facts["name"] and rb.get("name"):
            facts["name"] = str(rb["name"]).strip()
        if not facts["headline"] and rb.get("headline"):
            facts["headline"] = str(rb["headline"]).strip()
        if not facts["summary"] and rc.get("summary"):
            facts["summary"] = str(rc["summary"]).strip()
        if not facts["location"] and rb.get("location"):
            facts["location"] = str(rb["location"]).strip()
        for g in rc.get("skills") or []:
            for item in g.get("items") or []:
                _add_skill(str(item))
        if not facts["experiences"]:
            for e in rc.get("experience") or []:
                facts["experiences"].append({
                    "company": str(e.get("company") or "").strip(),
                    "title": str(e.get("title") or "").strip(),
                    "highlights": [str(b).strip() for b in (e.get("bullets") or []) if str(b).strip()],
                })
        if not facts["projects"]:
            for p in rc.get("projects") or []:
                facts["projects"].append({
                    "name": str(p.get("name") or "").strip(),
                    "description": str(p.get("description") or "").strip(),
                })
                for t in p.get("technologies") or []:
                    _add_skill(str(t))

    return facts


def _matching_skills(facts: Dict[str, Any], job_row: Dict[str, Any], limit: int = 5) -> List[str]:
    job_txt = " ".join([
        str(job_row.get("title") or ""),
        " ".join(str(t) for t in (job_row.get("tags") or []) if t),
        str(job_row.get("description") or ""),
    ])
    job_kws = {k.lower() for k in keywords.extract_keywords(job_txt)}
    matched = [s for s in facts["skills"] if keywords.canonical_skill(s).lower() in job_kws or s.lower() in job_kws]
    if matched:
        return matched[:limit]
    return facts["skills"][:limit]


def render_placeholders(template_body: str, context: Dict[str, str]) -> str:
    """Replace ``{{company}}``, ``{{role}}``, ``{{name}}``, ``{{top_skills}}``, ``{{hiring_manager}}``."""
    def _sub(match: re.Match[str]) -> str:
        key = match.group(1).strip().lower()
        return context.get(key, match.group(0))

    return re.sub(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}", _sub, template_body or "")


def _local_generate(
    facts: Dict[str, Any],
    job_row: Dict[str, Any],
    top_skills: List[str],
    tone: str,
    length: str,
    extra_context: str,
) -> str:
    company = str(job_row.get("company") or "your team").strip()
    role = str(job_row.get("title") or "this position").strip()
    name = facts["name"] or "[Your Name]"
    skills_phrase = ", ".join(top_skills) if top_skills else ""

    openers = {
        "professional": f"I am writing to express my interest in the {role} position at {company}.",
        "warm": f"I was excited to come across the {role} opening at {company} and would love to be considered for the team.",
        "confident": f"I am applying for the {role} role at {company}, where my background aligns closely with the work ahead.",
        "concise": f"I am applying for the {role} role at {company}.",
    }
    opening = openers.get(tone, openers["professional"])
    if facts["headline"] and length != "short":
        opening += f" As a {facts['headline']}, I focus on delivering reliable, high-impact work."
    elif facts["years_experience"] and length != "short":
        opening += f" I bring {facts['years_experience']} years of experience."

    paras: List[str] = ["Dear Hiring Team,", opening]

    # Body paragraph 1: relevant skills & latest experience
    exps = facts["experiences"]
    if exps and (exps[0].get("title") or exps[0].get("company")):
        e0 = exps[0]
        role_ref = " at ".join(x for x in (e0.get("title"), e0.get("company")) if x)
        exp_line = f"Most recently, I worked as {role_ref}." if e0.get("title") and e0.get("company") else f"In my recent work ({role_ref}), I contributed to core engineering and product goals."
        if skills_phrase:
            exp_line += f" My hands-on experience includes {skills_phrase}."
        if e0.get("highlights") and length != "short":
            exp_line += f" One relevant highlight: {e0['highlights'][0].rstrip('.')}."
        paras.append(exp_line)
    elif skills_phrase:
        paras.append(f"My background includes direct experience with {skills_phrase}.")
    elif facts["summary"]:
        paras.append(facts["summary"])
    else:
        paras.append("[ADD DETAIL: verify profile experience or select a resume to include specific qualifications.]")

    # Body paragraph 2 (medium/long)
    if length in ("medium", "long"):
        if len(exps) > 1 and (exps[1].get("title") or exps[1].get("company")):
            e1 = exps[1]
            role_ref = " at ".join(x for x in (e1.get("title"), e1.get("company")) if x)
            p2 = f"Prior to that, I served as {role_ref}."
            if e1.get("highlights"):
                p2 += f" There, I {e1['highlights'][0][0].lower() + e1['highlights'][0][1:].rstrip('.')}." if len(e1["highlights"][0]) > 1 else ""
            paras.append(p2)
        elif facts["projects"] and facts["projects"][0].get("name"):
            pr = facts["projects"][0]
            p2 = f"I have also built {pr['name']}"
            if pr.get("description"):
                p2 += f" — {pr['description'].rstrip('.')}"
            paras.append(p2 + ".")

    if length == "long" and facts["summary"]:
        if facts["summary"] not in " ".join(paras):
            paras.append(facts["summary"])

    if extra_context.strip():
        paras.append(extra_context.strip())

    closings = {
        "professional": f"Thank you for your time and consideration. I welcome the opportunity to discuss how I can contribute to {company} as {role}.",
        "warm": f"Thank you so much for considering my application. I would really enjoy speaking with the team about how I can support {company}.",
        "confident": f"I would welcome the chance to discuss how my background can accelerate {company}'s goals in this {role} role.",
        "concise": f"Thank you for considering my application. I look forward to connecting regarding the {role} role.",
    }
    paras.append(closings.get(tone, closings["professional"]))
    signoff = "Best regards," if tone != "warm" else "Warm regards,"
    paras.append(f"{signoff}\n{name}")
    return "\n\n".join(paras)


def generate(
    db: Session,
    user: Dict[str, Any],
    job_row: Dict[str, Any],
    resume_row: Optional[Dict[str, Any]] = None,
    tone: str = "professional",
    length: str = "medium",
    template_body: Optional[str] = None,
    extra_context: str = "",
) -> Dict[str, Any]:
    """Generate and persist a draft cover letter grounded in verified/resume facts."""
    tone_val = (tone or "professional").strip().lower()
    if tone_val not in TONES:
        tone_val = "professional"
    length_val = (length or "medium").strip().lower()
    if length_val not in LENGTHS:
        length_val = "medium"

    full_profile = profile_svc.get_full_profile(db, user["id"])
    facts = _extract_grounded_facts(full_profile, resume_row)
    top_skills = _matching_skills(facts, job_row, limit=5)

    company = str(job_row.get("company") or "Company").strip()
    role = str(job_row.get("title") or "Role").strip()
    title = f"Cover Letter — {role} at {company}"[:150]

    body = ""
    generated_by = "local"

    if template_body and template_body.strip():
        ctx = {
            "company": company,
            "role": role,
            "name": facts["name"] or "[Your Name]",
            "top_skills": ", ".join(top_skills) if top_skills else "[ADD SKILLS]",
            "hiring_manager": "Hiring Team",
        }
        body = render_placeholders(template_body.strip(), ctx)
        generated_by = "template"
    elif ai.available():
        # Enforce daily AI cap before calling provider
        cap = plans.limit(user, "ai_generations_per_day")
        used = plans.usage(db, user["id"], "ai_generations", "day")
        if used >= cap:
            raise PlanLimitExceeded(
                f"Your {plans.plan_for(user)['name']} plan allows {cap} AI generations per day. Upgrade for more.",
                details={"metric": "ai_generations", "limit": cap, "used": used},
            )
        word_targets = {"short": "150–200", "medium": "250–350", "long": "400–500"}
        prompt = (
            f"Write a {tone_val} cover letter ({word_targets[length_val]} words) for the role below.\n"
            "HARD RULES: Use ONLY facts in the Candidate Facts JSON. Never fabricate employers, titles, dates, degrees, "
            "metrics, or skills. If the candidate name is blank, sign off with [Your Name]. Return the letter body only.\n\n"
            f"Job Title: {role}\nCompany: {company}\nLocation: {job_row.get('location') or ''}\n"
            f"Job Description excerpt:\n{str(job_row.get('description') or '')[:3000]}\n\n"
            f"Matching skills: {', '.join(top_skills)}\n"
            f"Extra user context: {(extra_context or '').strip()[:600]}\n\n"
            f"Candidate Facts JSON:\n{facts}\n"
        )
        try:
            text = ai.complete(prompt, max_tokens=900, temperature=0.35).strip()
            if text:
                plans.consume(db, user, "ai_generations", "ai_generations_per_day", 1)
                body = text
                generated_by = "ai"
        except ai.AIError as exc:
            log.warning("AI cover letter generation failed, using local fallback: %s", exc)
            body = ""

    if not body:
        body = _local_generate(facts, job_row, top_skills, tone_val, length_val, extra_context or "")
        generated_by = "local"

    row = db.insert(
        "cover_letters",
        {
            "user_id": user["id"],
            "job_id": job_row.get("id"),
            "resume_id": resume_row["id"] if resume_row else None,
            "title": title,
            "body": body,
            "tone": tone_val,
            "generated_by": generated_by,
            "is_template": False,
            "status": "draft",
        },
    )
    activity.record(
        db,
        user_id=user["id"],
        actor="user",
        category="document",
        action="cover_letter_generated",
        message=f"Generated cover letter '{title}' ({generated_by})",
        entity_type="cover_letter",
        entity_id=row["id"],
        data={"job_id": job_row.get("id"), "generated_by": generated_by, "tone": tone_val, "length": length_val},
    )
    return row
