"""Jobicy public remote jobs v2 API adapter."""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from app.core import http
from app.integrations.base import NormalizedJob, SourceAdapter, clean_url
from app.integrations.normalize import (
    clean_tags,
    detect_remote_type,
    extract_seniority,
    normalize_employment_type,
    parse_date,
    parse_salary,
    prepare_description,
)

API_URL = "https://jobicy.com/api/v2/remote-jobs"


class JobicyAdapter(SourceAdapter):
    key = "jobicy"
    name = "Jobicy"
    kind = "api"
    description = "Curated remote jobs feed filterable by region, industry, and skill tag."
    website = "https://jobicy.com"
    compliance = "Official public v2 JSON API with attribution links."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = False
    config_schema = [
        {"key": "count", "label": "Max jobs", "type": "number", "required": False, "placeholder": "50", "help": "Number of jobs to fetch (1–50).", "secret": False},
        {"key": "tag", "label": "Keyword tag", "type": "text", "required": False, "placeholder": "python", "help": "Optional skill or role keyword.", "secret": False},
        {"key": "geo", "label": "Region / geo", "type": "text", "required": False, "placeholder": "usa", "help": "Optional geography slug (e.g. usa, europe, anywhere).", "secret": False},
        {"key": "industry", "label": "Industry", "type": "text", "required": False, "placeholder": "engineering", "help": "Optional industry slug.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        try:
            count = max(1, min(50, int(config.get("count") or 50)))
        except (TypeError, ValueError):
            count = 50
        params: Dict[str, Any] = {"count": count}
        for key in ("tag", "geo", "industry"):
            val = str(config.get(key) or "").strip()
            if val:
                params[key] = val
        data = http.get_json(API_URL, params=params)
        items = data.get("jobs") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        jobs: List[NormalizedJob] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("jobTitle") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            url = clean_url(item.get("url"))
            if not title or not ext_id or not url:
                continue
            desc_text, desc_html = prepare_description(item.get("jobDescription") or item.get("jobExcerpt"))
            location = str(item.get("jobGeo") or "Remote").strip() or "Remote"
            industries = item.get("jobIndustry") or []
            if isinstance(industries, str):
                industries = [industries]
            tags = clean_tags(list(industries) + ([item.get("jobLevel")] if item.get("jobLevel") else []))
            level_raw = str(item.get("jobLevel") or "")
            seniority = extract_seniority(f"{level_raw} {title}", desc_text, tags)
            smin, smax, curr = parse_salary(
                item.get("salaryMin") or item.get("annualSalaryMin"),
                item.get("salaryMax") or item.get("annualSalaryMax"),
                item.get("salaryCurrency") or "USD",
                period=item.get("salaryPeriod"),
            )
            jobs.append(
                NormalizedJob(
                    external_id=ext_id,
                    title=title,
                    company=str(item.get("companyName") or "").strip(),
                    company_logo=clean_url(item.get("companyLogo")),
                    url=url,
                    apply_url=url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text, explicit_remote=True),
                    employment_type=normalize_employment_type(item.get("jobType")),
                    seniority=seniority,
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=parse_date(item.get("pubDate")),
                    raw={"id": ext_id},
                )
            )
        return jobs
