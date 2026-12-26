"""Lever public Postings API adapter."""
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

POSTINGS_API = "https://api.lever.co/v0/postings/{company}"
SINGLE_API = "https://api.lever.co/v0/postings/{company}/{posting_id}"


def extract_company_slug(value: str) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://")):
        parsed = urlparse(s)
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            return parts[0]
    m = re.search(r"lever\.co/([^/?#]+)", s, re.I)
    if m:
        return m.group(1)
    return s.strip("/")


def parse_lever_url(url: str) -> Optional[tuple[str, str]]:
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    if "lever.co" not in host:
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 2:
        posting_id = parts[1]
        if posting_id == "apply" and len(parts) >= 3:
            posting_id = parts[2]
        return parts[0], posting_id
    return None


def _compose_html(item: Dict[str, Any]) -> str:
    chunks: List[str] = []
    if item.get("description"):
        chunks.append(str(item["description"]))
    for lst in item.get("lists") or []:
        if not isinstance(lst, dict):
            continue
        heading = str(lst.get("text") or "").strip()
        content = str(lst.get("content") or "").strip()
        if heading:
            chunks.append(f"<h3>{heading}</h3>")
        if content:
            chunks.append(f"<ul>{content}</ul>" if "<li" in content and "<ul" not in content else content)
    if item.get("additional"):
        chunks.append(str(item["additional"]))
    if not chunks and item.get("descriptionPlain"):
        chunks.append(str(item["descriptionPlain"]))
    return "\n".join(chunks)


def _normalize_item(item: Dict[str, Any], company_slug: str) -> Optional[NormalizedJob]:
    title = str(item.get("text") or item.get("title") or "").strip()
    ext_id = str(item.get("id") or "").strip()
    if not title or not ext_id:
        return None
    cats = item.get("categories") or {}
    location = str(cats.get("location") or "").strip()
    if not location and isinstance(cats.get("allLocations"), list):
        location = ", ".join(str(x) for x in cats["allLocations"][:3] if x)
    url = clean_url(item.get("hostedUrl")) or f"https://jobs.lever.co/{company_slug}/{ext_id}"
    apply_url = clean_url(item.get("applyUrl")) or url
    desc_text, desc_html = prepare_description(_compose_html(item))
    tags = clean_tags([cats.get("team"), cats.get("department"), cats.get("commitment"), item.get("workplaceType")])
    workplace = str(item.get("workplaceType") or "").lower()
    explicit_remote: Optional[bool] = True if workplace == "remote" else (False if workplace == "onsite" else None)
    sal = item.get("salaryRange") or {}
    if isinstance(sal, dict) and (sal.get("min") or sal.get("max")):
        smin, smax, curr = parse_salary(sal.get("min"), sal.get("max"), sal.get("currency") or "USD", period=sal.get("interval"))
    else:
        smin, smax, curr = parse_salary(desc_text[:1000])
    company = company_slug.replace("-", " ").replace("_", " ").title()
    return NormalizedJob(
        external_id=f"{company_slug}:{ext_id}",
        title=title,
        company=company,
        company_url=f"https://jobs.lever.co/{company_slug}",
        url=url,
        apply_url=apply_url,
        apply_method="ats",
        location=location,
        remote_type="hybrid" if workplace == "hybrid" else detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
        employment_type=normalize_employment_type(cats.get("commitment")),
        seniority=extract_seniority(title, desc_text, tags),
        salary_min=smin,
        salary_max=smax,
        salary_currency=curr,
        description=desc_text,
        description_html=desc_html,
        tags=tags,
        posted_at=parse_date(item.get("createdAt")),
        raw={"company_slug": company_slug, "posting_id": ext_id},
        source="lever",
    )


def fetch_company(slug: str) -> List[NormalizedJob]:
    slug = extract_company_slug(slug)
    if not slug:
        return []
    data = http.get_json(POSTINGS_API.format(company=slug), params={"mode": "json"})
    if not isinstance(data, list):
        return []
    out: List[NormalizedJob] = []
    for item in data:
        if isinstance(item, dict):
            nj = _normalize_item(item, slug)
            if nj:
                out.append(nj)
    return out


def fetch_single_job(slug: str, posting_id: str) -> Optional[NormalizedJob]:
    slug = extract_company_slug(slug)
    if not slug or not posting_id:
        return None
    data = http.get_json(SINGLE_API.format(company=slug, posting_id=posting_id))
    if not isinstance(data, dict):
        return None
    return _normalize_item(data, slug)


class LeverAdapter(SourceAdapter):
    key = "lever"
    name = "Lever"
    kind = "ats"
    description = "Pull open roles directly from public Lever career boards."
    website = "https://www.lever.co"
    compliance = "Uses Lever's official public Postings API (api.lever.co/v0/postings)."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "companies", "label": "Company slugs or URLs", "type": "list", "required": True, "placeholder": "netlify, netflix, spotify", "help": "Company slugs from jobs.lever.co/<slug> (comma or newline separated).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        companies = [extract_company_slug(c) for c in parse_list_config(config.get("companies"))]
        companies = [c for c in companies if c]
        if not companies:
            raise ValueError("Add at least one Lever company slug (e.g. netlify).")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for slug in companies[:25]:
            try:
                jobs.extend(fetch_company(slug))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
