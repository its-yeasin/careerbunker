"""Himalayas public remote jobs API adapter."""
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

API_URL = "https://himalayas.app/jobs/api"


class HimalayasAdapter(SourceAdapter):
    key = "himalayas"
    name = "Himalayas"
    kind = "api"
    description = "Remote jobs API with structured salary bands, seniority, and timezone restrictions."
    website = "https://himalayas.app"
    compliance = "Official public API feed with attribution links back to Himalayas."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = False
    config_schema = [
        {"key": "limit", "label": "Max jobs", "type": "number", "required": False, "placeholder": "20", "help": "Number of latest jobs to request per sync (max 50).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        try:
            limit = max(1, min(50, int(config.get("limit") or 20)))
        except (TypeError, ValueError):
            limit = 20
        data = http.get_json(API_URL, params={"limit": limit})
        items = data.get("jobs") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        jobs: List[NormalizedJob] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            url = clean_url(item.get("guid") or item.get("applicationLink"))
            if not title or not url:
                continue
            ext_id = str(item.get("guid") or url).strip()[:200]
            apply_url = clean_url(item.get("applicationLink")) or url
            desc_text, desc_html = prepare_description(item.get("description") or item.get("excerpt"))
            locs = item.get("locationRestrictions") or []
            if isinstance(locs, list) and locs:
                location = "Remote — " + ", ".join(str(x) for x in locs[:4] if x)
            else:
                location = "Remote (Worldwide)"
            seniorities = item.get("seniorities") or []
            seniority = extract_seniority(title, desc_text, seniorities if isinstance(seniorities, list) else [])
            tags = clean_tags(list(item.get("categories") or []) + list(seniorities if isinstance(seniorities, list) else []))
            smin, smax, curr = parse_salary(item.get("minSalary"), item.get("maxSalary"), item.get("currency") or "USD")
            jobs.append(
                NormalizedJob(
                    external_id=ext_id,
                    title=title,
                    company=str(item.get("companyName") or "").strip(),
                    company_logo=clean_url(item.get("companyLogo")),
                    url=url,
                    apply_url=apply_url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text, explicit_remote=True),
                    employment_type=normalize_employment_type(item.get("employmentType")),
                    seniority=seniority,
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=parse_date(item.get("pubDate")),
                    expires_at=parse_date(item.get("expiryDate")),
                    raw={"guid": ext_id},
                )
            )
        return jobs
