"""Job persistence, user attachment, serialization, and URL/manual import."""
from __future__ import annotations

import hashlib
import re
from datetime import timedelta
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

from app.core import http
from app.core.errors import AppError
from app.db import Session, iso, now_iso, parse_dt, utcnow
from app.integrations import normalize, registry
from app.integrations.base import NormalizedJob, clean_url
from app.integrations.sanitize import sanitize_html, truncate
from app.integrations.sources import ashby, career_pages, greenhouse, lever

BLOCKED_SCRAPE_DOMAINS: Tuple[Tuple[str, str], ...] = (
    ("linkedin.com", "linkedin"),
    ("indeed.com", "indeed"),
    ("wellfound.com", "wellfound"),
    ("angel.co", "wellfound"),
    ("glassdoor.com", "glassdoor"),
)

ATS_SOURCES = {"greenhouse", "lever", "ashby", "smartrecruiters", "workable"}


def _get_preferences(db: Session, user_id: str) -> Dict[str, Any]:
    row = db.find_one("job_preferences", {"user_id": user_id})
    if row is None:
        row = db.insert("job_preferences", {"user_id": user_id})
    return row  # type: ignore[return-value]


def _blocked_platform(url: str) -> Optional[str]:
    host = (urlparse(url or "").hostname or "").lower()
    if not host:
        return None
    for domain, key in BLOCKED_SCRAPE_DOMAINS:
        if host == domain or host.endswith("." + domain):
            return key
    return None


def upsert_jobs(db: Session, normalized_list: Iterable[NormalizedJob], source_key: str) -> List[Dict[str, Any]]:
    """Insert or refresh canonical ``jobs`` rows from normalized adapter items."""
    out: List[Dict[str, Any]] = []
    for item in normalized_list:
        title = str(item.title or "").strip()[:500]
        url = str(item.url or "").strip()[:2000]
        if not title:
            continue
        effective_source = (source_key or item.source or "manual").strip().lower()
        # Allow email_alerts to preserve linkedin/indeed/wellfound tag while keeping source accurate
        if effective_source == "email_alerts" and item.source in ("linkedin", "indeed", "wellfound", "email_alerts"):
            effective_source = item.source
        ext_id = str(item.external_id or "").strip()[:240]
        if not ext_id:
            ext_id = hashlib.sha256(f"{effective_source}|{url}|{title}".encode("utf-8")).hexdigest()[:32]
        company = str(item.company or "").strip()[:300]
        location = str(item.location or "").strip()[:300]
        fp = normalize.fingerprint(company, title, location)

        desc_text = str(item.description or "")[:100_000]
        desc_html = sanitize_html(item.description_html) if item.description_html else ""
        if desc_text and not desc_html:
            desc_text, desc_html = normalize.prepare_description(desc_text)
        elif desc_html and not desc_text:
            desc_text, desc_html = normalize.prepare_description(desc_html)

        apply_email = str(item.apply_email or "").strip()[:320]
        apply_url = str(item.apply_url or url).strip()[:2000]
        apply_method = item.apply_method or "external"
        if apply_email and (not apply_url or apply_method == "email"):
            apply_method = "email"
        elif effective_source in ATS_SOURCES and apply_method == "external":
            apply_method = "ats"

        posted_at = normalize.parse_date(item.posted_at) if item.posted_at else None
        expires_at = normalize.parse_date(item.expires_at) if item.expires_at else None
        tags = normalize.clean_tags(item.tags, limit=30)
        raw = item.raw if isinstance(item.raw, dict) else {}

        existing = db.find_one("jobs", {"source": effective_source, "external_id": ext_id})
        payload: Dict[str, Any] = {
            "source": effective_source,
            "external_id": ext_id,
            "fingerprint": fp,
            "url": url,
            "apply_url": apply_url,
            "apply_email": apply_email,
            "apply_method": apply_method,
            "title": title,
            "company": company,
            "company_url": str(item.company_url or "").strip()[:1000],
            "company_logo": str(item.company_logo or "").strip()[:1000],
            "location": location,
            "remote_type": item.remote_type if item.remote_type in ("remote", "hybrid", "onsite", "unknown") else "unknown",
            "employment_type": item.employment_type,
            "seniority": item.seniority,
            "salary_min": int(item.salary_min) if item.salary_min is not None else None,
            "salary_max": int(item.salary_max) if item.salary_max is not None else None,
            "salary_currency": str(item.salary_currency).upper()[:8] if item.salary_currency else None,
            "description": desc_text,
            "description_html": desc_html,
            "tags": tags,
            "posted_at": posted_at,
            "expires_at": expires_at,
            "is_active": True,
            "raw": raw,
        }
        if existing:
            # Avoid overwriting richer existing data with blanks on partial refreshes.
            for keep in ("company", "company_url", "company_logo", "location", "employment_type", "seniority", "salary_min", "salary_max", "salary_currency", "posted_at", "apply_email"):
                if not payload.get(keep) and existing.get(keep):
                    payload[keep] = existing[keep]
            if len(payload["description"]) < len(existing.get("description") or "") and len(payload["description"]) < 80:
                payload["description"] = existing["description"]
                payload["description_html"] = existing.get("description_html") or payload["description_html"]
            if not payload["tags"] and existing.get("tags"):
                payload["tags"] = existing["tags"]
            row = db.update("jobs", existing["id"], payload)
        else:
            row = db.insert("jobs", payload)
        if row:
            out.append(row)
    return out


def _matches_exclusion(job: Dict[str, Any], excluded_companies: Sequence[str], excluded_keywords: Sequence[str]) -> bool:
    comp = (job.get("company") or "").lower()
    for exc_c in excluded_companies:
        term = str(exc_c or "").strip().lower()
        if term and term in comp:
            return True
    if excluded_keywords:
        haystack = " ".join(
            [
                str(job.get("title") or ""),
                str(job.get("description") or ""),
                " ".join(str(t) for t in (job.get("tags") or [])),
            ]
        ).lower()
        for exc_k in excluded_keywords:
            term = str(exc_k or "").strip().lower()
            if not term:
                continue
            if re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", haystack):
                return True
    return False


def attach_jobs(
    db: Session,
    user_id: str,
    job_rows: Sequence[Dict[str, Any]],
    discovered_via: str,
    *,
    apply_filters: bool = True,
) -> List[Dict[str, Any]]:
    """Attach canonical jobs to ``user_id``, returning newly inserted ``user_jobs`` rows."""
    if not job_rows:
        return []
    prefs = _get_preferences(db, user_id)
    excluded_companies = prefs.get("excluded_companies") or []
    excluded_keywords = prefs.get("excluded_keywords") or []
    max_age_days = int(prefs.get("max_job_age_days") or 30)
    age_cutoff = utcnow() - timedelta(days=max(1, max_age_days))

    # Load existing job_ids and fingerprints for this user to prevent cross-source duplicates.
    existing_rows = db.all(
        "SELECT uj.job_id AS ejob_id, j.fingerprint AS efp, j.company AS ecomp "
        "FROM user_jobs uj JOIN jobs j ON j.id = uj.job_id WHERE uj.user_id = ?",
        [user_id],
        types={"ejob_id": "text", "efp": "text", "ecomp": "text"},
    )
    existing_job_ids = {r["ejob_id"] for r in existing_rows}
    existing_fps = {r["efp"] for r in existing_rows if r.get("efp") and r.get("ecomp")}

    created: List[Dict[str, Any]] = []
    for job in job_rows:
        jid = job["id"]
        if jid in existing_job_ids:
            continue
        fp = job.get("fingerprint") or ""
        if apply_filters and fp and job.get("company") and fp in existing_fps:
            continue
        if apply_filters:
            if _matches_exclusion(job, excluded_companies, excluded_keywords):
                continue
            posted = parse_dt(job.get("posted_at"))
            if posted and posted < age_cutoff:
                continue
        row = db.insert(
            "user_jobs",
            {
                "user_id": user_id,
                "job_id": jid,
                "status": "new",
                "discovered_via": discovered_via or job.get("source") or "",
            },
            on_conflict=("user_id", "job_id"),
        )
        if row:
            created.append(row)
            existing_job_ids.add(jid)
            if fp and job.get("company"):
                existing_fps.add(fp)
    return created


def attach_to_user(db: Session, user_id: str, job_rows: Sequence[Dict[str, Any]], discovered_via: str) -> int:
    """Attach canonical jobs to a user (applying exclusion & max age filters). Returns count added."""
    return len(attach_jobs(db, user_id, job_rows, discovered_via, apply_filters=True))


def serialize_user_job(
    uj: Dict[str, Any],
    job: Dict[str, Any],
    detail: bool = False,
    application_id: Optional[str] = None,
) -> Dict[str, Any]:
    src_key = job.get("source") or ""
    adapter = registry.get_source(src_key)
    source_name = adapter.name if adapter else src_key.replace("_", " ").title()
    desc = job.get("description") or ""
    job_payload: Dict[str, Any] = {
        "id": job["id"],
        "source": src_key,
        "source_name": source_name,
        "url": job.get("url") or "",
        "apply_url": job.get("apply_url") or job.get("url") or "",
        "apply_email": job.get("apply_email") or "",
        "apply_method": job.get("apply_method") or "external",
        "title": job.get("title") or "",
        "company": job.get("company") or "",
        "company_logo": job.get("company_logo") or "",
        "location": job.get("location") or "",
        "remote_type": job.get("remote_type") or "unknown",
        "employment_type": job.get("employment_type"),
        "seniority": job.get("seniority"),
        "salary_min": job.get("salary_min"),
        "salary_max": job.get("salary_max"),
        "salary_currency": job.get("salary_currency"),
        "tags": job.get("tags") or [],
        "posted_at": job.get("posted_at"),
        "description": desc if detail else truncate(desc, 400),
    }
    if detail:
        job_payload["description_html"] = sanitize_html(job.get("description_html") or "")
        job_payload["company_url"] = job.get("company_url") or ""
        job_payload["expires_at"] = job.get("expires_at")
    return {
        "id": uj["id"],
        "job_id": uj["job_id"],
        "status": uj.get("status") or "new",
        "match_score": int(uj.get("match_score") or 0),
        "match_breakdown": uj.get("match_breakdown") or {},
        "match_reasons": uj.get("match_reasons") or [],
        "match_gaps": uj.get("match_gaps") or [],
        "match_engine": uj.get("match_engine") or "local",
        "match_summary": uj.get("match_summary") or "",
        "priority": uj.get("priority") or "normal",
        "labels": uj.get("labels") or [],
        "category": uj.get("category"),
        "notes": uj.get("notes"),
        "saved_at": uj.get("saved_at"),
        "created_at": uj.get("created_at"),
        "discovered_via": uj.get("discovered_via"),
        "application_id": application_id,
        "job": job_payload,
    }


def get_user_job(db: Session, user_id: str, id_or_job_id: str) -> Optional[Tuple[Dict[str, Any], Dict[str, Any]]]:
    uj = db.find_one("user_jobs", {"id": id_or_job_id, "user_id": user_id})
    if uj is None:
        uj = db.find_one("user_jobs", {"job_id": id_or_job_id, "user_id": user_id})
    if uj is None:
        return None
    job = db.get("jobs", uj["job_id"])
    if job is None:
        return None
    return uj, job


def _fetch_from_url(url: str) -> Tuple[Optional[NormalizedJob], str, Optional[str]]:
    """Try ATS public APIs first, then generic JSON-LD with robots.txt honored.

    Returns ``(job_or_none, source_key, error_message_or_none)``.
    """
    gh = greenhouse.parse_greenhouse_url(url)
    if gh:
        try:
            nj = greenhouse.fetch_single_job(*gh)
            if nj:
                return nj, "greenhouse", None
        except Exception as exc:  # noqa: BLE001
            return None, "greenhouse", f"Could not fetch Greenhouse posting: {exc}"

    lv = lever.parse_lever_url(url)
    if lv:
        try:
            nj = lever.fetch_single_job(*lv)
            if nj:
                return nj, "lever", None
        except Exception as exc:  # noqa: BLE001
            return None, "lever", f"Could not fetch Lever posting: {exc}"

    ab = ashby.parse_ashby_url(url)
    if ab:
        try:
            nj = ashby.fetch_single_job(*ab)
            if nj:
                return nj, "ashby", None
        except Exception as exc:  # noqa: BLE001
            return None, "ashby", f"Could not fetch Ashby posting: {exc}"

    try:
        html_text = http.get_text(url, respect_robots=True)
    except http.RobotsDisallowed:
        return None, "manual", "This site's robots.txt disallows automated fetching. Please paste the job title, company, and description manually."
    except Exception as exc:  # noqa: BLE001
        return None, "manual", f"Could not fetch URL ({exc}). Please provide title, company, and description manually."

    found = career_pages.extract_job_postings_from_html(html_text, url)
    if found:
        return found[0], "career_pages", None
    return None, "manual", "No structured JobPosting metadata (JSON-LD) was found on that page. Please enter the title, company, and description manually."


def import_job(
    db: Session,
    user: Dict[str, Any],
    url: Optional[str] = None,
    fields: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """Import a job by URL (ATS API or JSON-LD) or manual fields, attach and score it."""
    f = dict(fields or {})
    raw_url = str(url or f.get("url") or "").strip()
    if raw_url and not clean_url(raw_url):
        raise AppError("Enter a valid http:// or https:// job URL.", code="invalid_url")

    has_manual_title = bool(str(f.get("title") or "").strip())
    blocked = _blocked_platform(raw_url) if raw_url else None
    fetched: Optional[NormalizedJob] = None
    source_key = "manual"
    fetch_error: Optional[str] = None

    if blocked:
        source_key = blocked if blocked in ("linkedin", "indeed", "wellfound") else "manual"
        if not has_manual_title:
            raise AppError(
                f"CareerBunker does not scrape {blocked.title()} to respect platform policies. "
                "Please include the job title, company, and description manually (or forward official job-alert emails via IMAP).",
                code="scraping_not_allowed",
                status_code=400,
            )
    elif raw_url:
        fetched, source_key, fetch_error = _fetch_from_url(raw_url)
        if fetched is None and not has_manual_title:
            raise AppError(fetch_error or "Could not import job from that URL.", code="import_failed", status_code=400)

    # Merge fetched fields with explicit manual overrides.
    title = str(f.get("title") or (fetched.title if fetched else "")).strip()
    if not title:
        raise AppError("A job title is required to import a job.", code="validation_error", status_code=422)
    company = str(f.get("company") or (fetched.company if fetched else "")).strip()
    location = str(f.get("location") or (fetched.location if fetched else "")).strip()
    raw_desc = f.get("description") if f.get("description") not in (None, "") else (fetched.description_html or fetched.description if fetched else "")
    desc_text, desc_html = normalize.prepare_description(raw_desc)
    final_url = raw_url or (fetched.url if fetched else "")
    apply_url = clean_url(f.get("apply_url")) or (fetched.apply_url if fetched else "") or final_url
    apply_email = str(f.get("apply_email") or (fetched.apply_email if fetched else "")).strip()

    smin = f.get("salary_min") if f.get("salary_min") is not None else (fetched.salary_min if fetched else None)
    smax = f.get("salary_max") if f.get("salary_max") is not None else (fetched.salary_max if fetched else None)
    scurr = f.get("salary_currency") or (fetched.salary_currency if fetched else None)
    if (smin is not None or smax is not None) and not scurr:
        scurr = "USD"

    remote_type = str(f.get("remote_type") or "").strip().lower()
    if remote_type not in ("remote", "hybrid", "onsite", "unknown"):
        remote_type = fetched.remote_type if fetched else normalize.detect_remote_type(location, title, desc_text)
    emp_type = normalize.normalize_employment_type(f.get("employment_type")) or (fetched.employment_type if fetched else None)
    seniority = str(f.get("seniority") or "").strip().lower() or (fetched.seniority if fetched else normalize.extract_seniority(title, desc_text))
    tags = normalize.clean_tags(f.get("tags") or (fetched.tags if fetched else []))

    ext_id = fetched.external_id if fetched else hashlib.sha256(f"{source_key}|{final_url}|{company}|{title}".encode("utf-8")).hexdigest()[:24]
    apply_method = "email" if apply_email and (not f.get("apply_url") and (not fetched or not fetched.apply_url or fetched.apply_url == final_url)) else (
        "ats" if source_key in ATS_SOURCES else (fetched.apply_method if fetched else "external")
    )

    nj = NormalizedJob(
        external_id=ext_id,
        title=title,
        company=company,
        company_url=fetched.company_url if fetched else "",
        company_logo=fetched.company_logo if fetched else "",
        url=final_url,
        apply_url=apply_url,
        apply_email=apply_email,
        apply_method=apply_method,
        location=location,
        remote_type=remote_type,
        employment_type=emp_type,
        seniority=seniority,
        salary_min=int(smin) if smin not in (None, "") else None,
        salary_max=int(smax) if smax not in (None, "") else None,
        salary_currency=scurr,
        description=desc_text,
        description_html=desc_html,
        tags=tags,
        posted_at=(fetched.posted_at if fetched and fetched.posted_at else now_iso()),
        raw={"imported_by": user["id"], "manual": fetched is None},
        source=source_key,
    )
    job_row = upsert_jobs(db, [nj], source_key)[0]
    existing_uj = db.find_one("user_jobs", {"user_id": user["id"], "job_id": job_row["id"]})
    if existing_uj:
        uj = existing_uj
    else:
        uj = db.insert(
            "user_jobs",
            {"user_id": user["id"], "job_id": job_row["id"], "status": "new", "discovered_via": source_key},
        )
    # Score immediately so the API response has a meaningful match_score.
    from app.services import matching, profile as profile_svc

    full_profile = profile_svc.get_full_profile(db, user["id"])
    prefs = _get_preferences(db, user["id"])
    scored = matching.score_job(full_profile, prefs, job_row)
    uj = db.update(
        "user_jobs",
        uj["id"],
        {
            "match_score": scored["score"],
            "match_breakdown": scored["breakdown"],
            "match_reasons": scored["reasons"],
            "match_gaps": scored["gaps"],
            "match_engine": scored["engine"],
            "match_summary": scored["summary"],
        },
        user_id=user["id"],
    )
    return uj, job_row  # type: ignore[return-value]
