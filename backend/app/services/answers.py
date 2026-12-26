"""Answer Library matching, profile-field mapping, and grounded AI/local drafting.

Drafted answers are ALWAYS returned with ``verified=False`` and are never
persisted automatically.  Only verified profile facts may feed drafting.
"""
from __future__ import annotations

import logging
import re
from typing import Any, Dict, List, Optional, Set, Tuple

from app.core.errors import PlanLimitExceeded
from app.db import Session
from app.services import ai, plans, profile as profile_svc

log = logging.getLogger(__name__)

_STOPWORDS = {
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "do", "does", "did", "have", "has", "had", "can", "could", "will", "would",
    "shall", "should", "may", "might", "must", "to", "of", "in", "on", "at",
    "for", "with", "by", "from", "as", "about", "into", "or", "and", "if",
    "that", "this", "these", "those", "it", "its", "your", "you", "yours",
    "what", "which", "who", "how", "when", "where", "please", "provide",
    "enter", "list", "share", "tell", "us", "me", "my", "position", "role",
    "job", "application", "company", "here", "any",
}

# Canonical key -> synonym phrases for fuzzy matching and question normalization
_SYNONYM_MAP: Dict[str, Tuple[str, ...]] = {
    "visa_sponsorship": (
        "visa sponsorship", "require sponsorship", "need sponsorship", "sponsor visa",
        "sponsorship now or in the future", "h1b", "work permit sponsorship",
        "immigration sponsorship", "require a visa",
    ),
    "work_authorization": (
        "authorized to work", "legally authorized", "eligible to work",
        "right to work", "work authorization", "work eligibility", "permitted to work",
        "legally eligible", "citizenship", "work permit",
    ),
    "notice_period": (
        "notice period", "when can you start", "availability", "available to start",
        "start date", "earliest start", "soonest start", "how soon", "available start",
    ),
    "salary_expectation": (
        "salary expectation", "salary expectations", "expected salary",
        "compensation expectation", "desired salary", "expected compensation",
        "target salary", "salary range", "pay expectation", "expected pay",
        "compensation range", "desired compensation", "hourly rate", "annual salary",
    ),
    "relocation": (
        "willing to relocate", "relocation", "relocate", "open to relocating",
        "move to", "re-locate",
    ),
    "years_experience": (
        "years of experience", "years experience", "how many years", "yoe",
        "professional experience", "total experience", "work experience years",
    ),
    "linkedin_profile": ("linkedin", "linkedin url", "linkedin profile"),
    "github_profile": ("github", "github url", "github profile", "git profile"),
    "portfolio": ("portfolio", "personal website", "website url", "personal site", "homepage", "blog url"),
    "remote_experience": ("remote experience", "working remotely", "worked remotely", "remote work", "remote setup"),
    "why_company": ("why do you want to work", "why this company", "why join", "interest in our company"),
    "why_role": ("why are you interested", "why this role", "why this position", "good fit"),
    "greatest_strength": ("greatest strength", "biggest strength", "core strength", "top strength"),
    "challenging_project": ("challenging project", "hardest project", "proud of", "complex project", "impactful project"),
    "how_heard": ("how did you hear", "where did you hear", "referral source", "hear about this"),
    "pronouns": ("pronouns", "preferred pronouns"),
    "timezone_overlap": ("time zone", "timezone", "overlap hours", "working hours"),
    "english_level": ("english proficiency", "english level", "english fluency", "speak english"),
    "background_check": ("background check", "drug test", "screening"),
    "over_18": ("at least 18", "over 18", "18 years of age", "18 or older"),
}

_TOKEN_SYNONYMS: Dict[str, str] = {
    "authorised": "authorized",
    "eligible": "authorized",
    "legally": "authorized",
    "sponsor": "sponsorship",
    "visa": "sponsorship",
    "compensation": "salary",
    "pay": "salary",
    "rate": "salary",
    "expected": "expectation",
    "expectations": "expectation",
    "desired": "expectation",
    "target": "expectation",
    "relocating": "relocation",
    "relocate": "relocation",
    "move": "relocation",
    "yrs": "years",
    "yoe": "years",
    "availability": "available",
    "notice": "start",
    "earliest": "start",
    "soonest": "start",
    "site": "website",
    "homepage": "website",
    "portfolio": "website",
    "mobile": "phone",
    "telephone": "phone",
    "cell": "phone",
    "proficiency": "level",
    "fluency": "level",
}


def normalize_question(q: str) -> str:
    s = (q or "").lower()
    s = re.sub(r"[^a-z0-9\s]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _content_tokens(q: str) -> Set[str]:
    norm = normalize_question(q)
    tokens = set()
    for t in norm.split():
        if t in _STOPWORDS:
            continue
        mapped = _TOKEN_SYNONYMS.get(t, t)
        tokens.add(mapped)
    return tokens


def question_key_for(q: str) -> str:
    """Map a question string to a canonical key (or a normalized slug)."""
    norm = normalize_question(q)
    if not norm:
        return ""
    best_key = ""
    best_len = 0
    for key, phrases in _SYNONYM_MAP.items():
        for ph in phrases:
            if ph in norm and len(ph) > best_len:
                best_key = key
                best_len = len(ph)
    if best_key:
        return best_key
    toks = [t for t in norm.split() if t not in _STOPWORDS][:4]
    return "_".join(toks) or norm.replace(" ", "_")[:48]


def _jaccard(a: Set[str], b: Set[str]) -> float:
    if not a or not b:
        return 0.0
    inter = len(a & b)
    union = len(a | b)
    return inter / union if union else 0.0


def match_questions(
    db: Session,
    user_id: str,
    questions: List[str],
    platform: str = "",
) -> List[Dict[str, Any]]:
    """Match a list of application form questions against the user's Answer Library."""
    entries = db.find("answer_entries", {"user_id": user_id})
    plat = (platform or "").strip().lower()

    results: List[Dict[str, Any]] = []
    for q in questions:
        q_str = (q or "").strip()
        q_norm = normalize_question(q_str)
        q_key = question_key_for(q_str)
        q_toks = _content_tokens(q_str)

        best_row: Optional[Dict[str, Any]] = None
        best_score = 0.0

        for entry in entries:
            e_plat = str(entry.get("platform") or "").strip().lower()
            # Skip entries scoped strictly to another platform
            if plat and e_plat and e_plat != plat:
                continue
            if not plat and e_plat:
                # Generic query can still match platform-specific if no generic exists, slight penalty
                plat_adj = -0.02
            elif plat and e_plat == plat:
                plat_adj = 0.05
            else:
                plat_adj = 0.0

            e_q = str(entry.get("question") or "")
            e_norm = normalize_question(e_q)
            e_key = str(entry.get("question_key") or "").strip().lower() or question_key_for(e_q)
            e_toks = _content_tokens(e_q)

            if q_norm and q_norm == e_norm:
                raw = 1.0
            elif q_key and e_key and q_key == e_key and q_key in _SYNONYM_MAP:
                raw = 0.94
            else:
                jac = _jaccard(q_toks, e_toks)
                overlap = (len(q_toks & e_toks) / min(len(q_toks), len(e_toks))) if (q_toks and e_toks) else 0.0
                sub_bonus = 0.25 if (q_norm and e_norm and (q_norm in e_norm or e_norm in q_norm) and min(len(q_norm), len(e_norm)) >= 8) else 0.0
                raw = min(0.92, max(jac, jac * 0.65 + overlap * 0.35) + sub_bonus)

            score = max(0.0, min(1.0, raw + plat_adj))
            # Prefer higher score; tie-break by verified, then non-empty answer, then platform-specific
            if best_row is None or score > best_score + 1e-6 or (
                abs(score - best_score) <= 1e-6
                and (
                    (bool(entry.get("platform")) and not bool(best_row.get("platform")))
                    or (bool(entry.get("verified")) and not bool(best_row.get("verified")))
                    or (bool(entry.get("answer")) and not bool(best_row.get("answer")))
                )
            ):
                best_row = entry
                best_score = score

        if best_row is not None and best_score >= 0.38:
            results.append({"question": q, "match": best_row, "confidence": round(best_score, 2)})
        else:
            results.append({"question": q, "match": None, "confidence": 0.0})

    return results


def _format_work_auth(val: Any) -> Optional[str]:
    if not val:
        return None
    if isinstance(val, str):
        return val.strip() or None
    if isinstance(val, list):
        parts = []
        for item in val:
            if isinstance(item, dict):
                country = str(item.get("country") or "").strip()
                status = str(item.get("status") or "").strip()
                note = str(item.get("note") or "").strip()
                seg = " — ".join(x for x in (country, status) if x)
                if note:
                    seg = f"{seg} ({note})" if seg else note
                if seg:
                    parts.append(seg)
            elif item:
                parts.append(str(item).strip())
        return "; ".join(parts) or None
    return str(val).strip() or None


def answer_for_profile_field(full_profile: Dict[str, Any], question: str) -> Tuple[Optional[str], bool, Optional[str]]:
    """Map a common form question to ``(value, verified, profile_field_name)``."""
    prof = full_profile.get("profile") or {}
    norm = normalize_question(question)
    if not norm:
        return None, False, None

    def _ret(field: str, formatted: Optional[str]) -> Tuple[Optional[str], bool, Optional[str]]:
        if formatted is None or str(formatted).strip() == "":
            return None, False, field
        return str(formatted).strip(), profile_svc.is_field_verified(prof, field), field

    # Specific URL / contact checks first
    if "linkedin" in norm:
        return _ret("linkedin_url", prof.get("linkedin_url"))
    if "github" in norm:
        return _ret("github_url", prof.get("github_url"))
    if "portfolio" in norm:
        val = prof.get("portfolio_url") or prof.get("website")
        fld = "portfolio_url" if prof.get("portfolio_url") else "website"
        return _ret(fld, val)
    if any(k in norm for k in ("website", "personal site", "homepage", "blog url")):
        val = prof.get("website") or prof.get("portfolio_url")
        fld = "website" if prof.get("website") else "portfolio_url"
        return _ret(fld, val)
    if "email" in norm or "e mail" in norm:
        return _ret("email", prof.get("email"))
    if any(k in norm for k in ("phone", "mobile", "telephone", "cell number", "contact number")):
        return _ret("phone", prof.get("phone"))
    if any(k in norm for k in ("full name", "your name", "legal name", "first and last name")) or norm == "name":
        return _ret("full_name", prof.get("full_name"))

    # Eligibility / logistics
    if any(k in norm for k in ("sponsorship", "sponsor", "visa")):
        val = prof.get("requires_sponsorship")
        if val is None:
            return None, False, "requires_sponsorship"
        return ("Yes" if val else "No"), profile_svc.is_field_verified(prof, "requires_sponsorship"), "requires_sponsorship"

    if any(k in norm for k in ("authorized to work", "legally authorized", "eligible to work", "work authorization", "right to work", "work permit", "work eligibility")):
        return _ret("work_authorization", _format_work_auth(prof.get("work_authorization")))

    if any(k in norm for k in ("relocat", "willing to move")):
        val = prof.get("willing_to_relocate")
        if val is None:
            return None, False, "willing_to_relocate"
        return ("Yes" if val else "No"), profile_svc.is_field_verified(prof, "willing_to_relocate"), "willing_to_relocate"

    if any(k in norm for k in ("earliest start", "start date")):
        if prof.get("earliest_start_date"):
            return _ret("earliest_start_date", prof.get("earliest_start_date"))
        if prof.get("availability"):
            return _ret("availability", prof.get("availability"))
        return None, False, "earliest_start_date"

    if any(k in norm for k in ("notice period", "availability", "available to start", "when can you start", "how soon")):
        if prof.get("availability"):
            return _ret("availability", prof.get("availability"))
        if prof.get("notice_period_days") is not None:
            days = int(prof["notice_period_days"])
            return _ret("notice_period_days", f"{days} days" if days else "Immediate")
        return None, False, "availability"

    # Compensation
    if any(k in norm for k in ("salary", "compensation", "expected pay", "desired pay", "pay expectation", "rate expectation")):
        smin = prof.get("salary_expectation_min")
        smax = prof.get("salary_expectation_max")
        cur = prof.get("salary_currency") or "USD"
        per = prof.get("salary_period") or "year"
        if smin is not None and smax is not None:
            ver = profile_svc.is_field_verified(prof, "salary_expectation_min") and profile_svc.is_field_verified(prof, "salary_expectation_max")
            return f"{cur} {int(smin):,}–{int(smax):,} / {per}", ver, "salary_expectation_min"
        if smin is not None:
            return _ret("salary_expectation_min", f"{cur} {int(smin):,} / {per}")
        if smax is not None:
            return _ret("salary_expectation_max", f"{cur} {int(smax):,} / {per}")
        return None, False, "salary_expectation_min"

    # Experience
    if any(k in norm for k in ("years of experience", "years experience", "how many years", "yoe")):
        yrs = prof.get("years_experience")
        if yrs is None:
            return None, False, "years_experience"
        yrs_str = str(int(yrs)) if float(yrs).is_integer() else f"{float(yrs):.1f}"
        return _ret("years_experience", yrs_str)

    # Location
    if any(k in norm for k in ("location", "city", "where are you based", "current address", "country of residence")):
        loc = prof.get("location")
        if not loc:
            loc = ", ".join(x for x in (prof.get("city"), prof.get("country")) if x)
        return _ret("location", loc)

    return None, False, None


def draft_answer(
    db: Session,
    user: Dict[str, Any],
    question: str,
    answer_type: str = "text",
) -> Dict[str, Any]:
    """Draft an answer strictly from verified profile facts. Always returns ``verified=False``."""
    full_profile = profile_svc.get_full_profile(db, user["id"])
    vf = profile_svc.verified_facts(full_profile)

    # Check direct verified profile field mapping first
    val, is_ver, field_name = answer_for_profile_field(full_profile, question)
    if val is not None and is_ver and field_name:
        return {
            "answer": val,
            "engine": "local",
            "grounded_on": ["profile"],
            "verified": False,
        }

    grounded_on: List[str] = []
    if vf.get("profile"):
        grounded_on.append("profile")
    for sec in profile_svc.SECTIONS:
        if vf.get(sec):
            grounded_on.append(sec)

    if not grounded_on:
        return {
            "answer": "[ADD DETAIL: verify relevant facts in your Candidate Profile so CareerBunker can draft a grounded answer.]",
            "engine": "local",
            "grounded_on": [],
            "verified": False,
        }

    if ai.available():
        cap = plans.limit(user, "ai_generations_per_day")
        used = plans.usage(db, user["id"], "ai_generations", "day")
        if used < cap:
            prompt = (
                f"Draft a concise job-application answer (type: {answer_type}) to the question below.\n"
                "HARD RULES: Use ONLY facts in the Verified Candidate Facts JSON below. Never guess or invent "
                "work authorization, visa sponsorship, salary, notice period, metrics, employers, titles, or dates. "
                "If the required fact is missing, respond with a short [ADD DETAIL: ...] placeholder.\n\n"
                f"Question: {question}\n\n"
                f"Verified Candidate Facts JSON:\n{vf}\n"
            )
            try:
                draft = ai.complete(prompt, max_tokens=300, temperature=0.25).strip()
                if draft:
                    plans.consume(db, user, "ai_generations", "ai_generations_per_day", 1)
                    return {
                        "answer": draft,
                        "engine": "ai",
                        "grounded_on": grounded_on,
                        "verified": False,
                    }
            except (ai.AIError, PlanLimitExceeded) as exc:
                log.warning("AI answer draft failed, using local fallback: %s", exc)

    # Deterministic local fallback using ONLY verified facts
    norm = normalize_question(question)
    vp = vf.get("profile") or {}
    v_skills = [str(s.get("name") or "").strip() for s in (vf.get("skills") or []) if s.get("name")]
    v_exps = vf.get("experiences") or []
    v_projs = vf.get("projects") or []

    # Sensitive eligibility/logistics fields must not be guessed when unverified/missing
    if any(k in norm for k in ("visa", "sponsor", "authorized", "eligible", "salary", "compensation", "notice", "start date", "relocat", "pronoun", "background check", "over 18")):
        return {
            "answer": "[ADD DETAIL: please enter and verify this information directly — CareerBunker never guesses eligibility or compensation answers.]",
            "engine": "local",
            "grounded_on": [],
            "verified": False,
        }

    if any(k in norm for k in ("project", "proud", "challeng", "built")):
        if v_projs:
            p0 = v_projs[0]
            txt = f"One project I built is {p0.get('name', 'a recent project')}."
            if p0.get("description"):
                txt += f" {str(p0['description']).strip()}"
            if p0.get("technologies"):
                txt += f" Technologies used: {', '.join(str(t) for t in p0['technologies'][:6])}."
            return {"answer": txt, "engine": "local", "grounded_on": ["projects"], "verified": False}
        if v_exps and v_exps[0].get("highlights"):
            e0 = v_exps[0]
            txt = f"During my time as {e0.get('title', '')} at {e0.get('company', '')}, I delivered: {e0['highlights'][0]}."
            return {"answer": txt, "engine": "local", "grounded_on": ["experiences"], "verified": False}

    if any(k in norm for k in ("strength", "skill", "good fit", "why role", "why are you")):
        parts: List[str] = []
        used_secs: List[str] = []
        if vp.get("headline"):
            parts.append(f"I am a {vp['headline']}.")
            used_secs.append("profile")
        if v_skills:
            parts.append(f"My core verified skills include {', '.join(v_skills[:6])}.")
            used_secs.append("skills")
        if v_exps:
            e0 = v_exps[0]
            parts.append(f"Most recently, I worked as {e0.get('title', '')} at {e0.get('company', '')}.")
            used_secs.append("experiences")
        if parts:
            return {"answer": " ".join(parts), "engine": "local", "grounded_on": used_secs, "verified": False}

    if vp.get("summary"):
        return {"answer": str(vp["summary"]).strip(), "engine": "local", "grounded_on": ["profile"], "verified": False}
    if v_exps:
        e0 = v_exps[0]
        ans = f"I worked as {e0.get('title', '')} at {e0.get('company', '')}."
        if e0.get("highlights"):
            ans += f" {e0['highlights'][0]}"
        return {"answer": ans, "engine": "local", "grounded_on": ["experiences"], "verified": False}
    if v_skills:
        return {
            "answer": f"Verified skills: {', '.join(v_skills[:8])}. [ADD DETAIL]",
            "engine": "local",
            "grounded_on": ["skills"],
            "verified": False,
        }

    return {
        "answer": "[ADD DETAIL: add and verify relevant facts in your profile to complete this answer.]",
        "engine": "local",
        "grounded_on": [],
        "verified": False,
    }
