"""Ashby public Job Board API adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.core import http
from app.integrations.base import NormalizedJob, SourceAdapter, clean_url, parse_list_config
from app.integrations.normalize import (
    clean_tags,
    detect_remote_type,
    extract_seniority,
    normalize_employment_type,
    parse_date,
    parse_salary,
    prepare_description,
)

BOARD_API = "https://api.ashbyhq.com/posting-api/job-board/{slug}"


def extract_board_slug(value: str) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://")):
        parsed = urlparse(s)
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            return parts[0]
    m = re.search(r"ashbyhq\.com/([^/?#]+)", s, re.I)
    if m:
        return m.group(1)
    return s.strip("/")


def parse_ashby_url(url: str) -> Optional[tuple[str, str]]:
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    if "ashbyhq.com" not in host:
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 2:
        return parts[0], parts[1]
    return None


def _parse_comp(comp: Any) -> tuple[Optional[int], Optional[int], Optional[str]]:
    if not isinstance(comp, dict):
        return None, None, None
    summary = comp.get("compensationTierSummary") or ""
    if summary:
        parsed = parse_salary(summary)
        if parsed[0] or parsed[1]:
            return parsed
    for component in comp.get("summaryComponents") or []:
        if not isinstance(component, dict):
            continue
        if component.get("compensationType") in ("Salary", None):
            min_v = component.get("minValue")
            max_v = component.get("maxValue")
            if min_v or max_v:
                return parse_salary(min_v, max_v, component.get("currencyCode") or "USD", period=component.get("interval"))
    return None, None, None


def _normalize_item(item: Dict[str, Any], slug: str) -> Optional[NormalizedJob]:
    title = str(item.get("title") or "").strip()
    ext_id = str(item.get("id") or "").strip()
    if not title or not ext_id:
        return None
    url = clean_url(item.get("jobUrl")) or f"https://jobs.ashbyhq.com/{slug}/{ext_id}"
    apply_url = clean_url(item.get("applyUrl")) or url
    location = str(item.get("location") or "").strip()
    if not location and isinstance(item.get("secondaryLocations"), list):
        names = [l.get("location") for l in item["secondaryLocations"] if isinstance(l, dict) and l.get("location")]
        location = ", ".join(names[:3])
    raw_desc = item.get("descriptionHtml") or item.get("descriptionPlain") or ""
    desc_text, desc_html = prepare_description(raw_desc)
    tags = clean_tags([item.get("department"), item.get("team"), item.get("workplaceType")])
    workplace = str(item.get("workplaceType") or "").lower()
    explicit_remote: Optional[bool] = item.get("isRemote") if isinstance(item.get("isRemote"), bool) else (True if workplace == "remote" else None)
    smin, smax, curr = _parse_comp(item.get("compensation"))
    if not smin and not smax:
        smin, smax, curr = parse_salary(desc_text[:1000])
    company = slug.replace("-", " ").replace("_", " ").title()
    return NormalizedJob(
        external_id=f"{slug}:{ext_id}",
        title=title,
        company=company,
        company_url=f"https://jobs.ashbyhq.com/{slug}",
        url=url,
        apply_url=apply_url,
        apply_method="ats",
        location=location or ("Remote" if explicit_remote else ""),
        remote_type="hybrid" if workplace == "hybrid" else detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
        employment_type=normalize_employment_type(item.get("employmentType")),
        seniority=extract_seniority(title, desc_text, tags),
        salary_min=smin,
        salary_max=smax,
        salary_currency=curr,
        description=desc_text,
        description_html=desc_html,
        tags=tags,
        posted_at=parse_date(item.get("publishedAt") or item.get("updatedAt")),
        raw={"board": slug, "job_id": ext_id},
        source="ashby",
    )


def fetch_board(slug: str) -> List[NormalizedJob]:
    slug = extract_board_slug(slug)
    if not slug:
        return []
    data = http.get_json(BOARD_API.format(slug=slug), params={"includeCompensation": "true"})
    items = data.get("jobs") if isinstance(data, dict) else []
    if not isinstance(items, list):
        return []
    out: List[NormalizedJob] = []
    for item in items:
        if isinstance(item, dict) and item.get("isListed", True) is not False:
            nj = _normalize_item(item, slug)
            if nj:
                out.append(nj)
    return out


def fetch_single_job(slug: str, job_id: str) -> Optional[NormalizedJob]:
    for job in fetch_board(slug):
        if job.external_id.endswith(f":{job_id}") or job_id in job.url:
            return job
    return None


class AshbyAdapter(SourceAdapter):
    key = "ashby"
    name = "Ashby"
    kind = "ats"
    description = "Sync openings from public Ashby job boards used by fast-growing startups."
    website = "https://www.ashbyhq.com"
    compliance = "Uses Ashby's official public Posting API (api.ashbyhq.com/posting-api)."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "boards", "label": "Board slugs or URLs", "type": "list", "required": True, "placeholder": "linear, ramp, notion", "help": "Organization slugs from jobs.ashbyhq.com/<slug> (comma or newline separated).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        boards = [extract_board_slug(b) for b in parse_list_config(config.get("boards"))]
        boards = [b for b in boards if b]
        if not boards:
            raise ValueError("Add at least one Ashby board slug (e.g. linear).")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for slug in boards[:25]:
            try:
                jobs.extend(fetch_board(slug))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
