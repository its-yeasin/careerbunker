"""Arbeitnow public job-board API adapter."""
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

API_URL = "https://www.arbeitnow.com/api/job-board-api"


class ArbeitnowAdapter(SourceAdapter):
    key = "arbeitnow"
    name = "Arbeitnow"
    kind = "api"
    description = "Public API featuring remote, European, and visa-sponsorship friendly tech roles."
    website = "https://www.arbeitnow.com"
    compliance = "Official public job board API. Links back to original job listings."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = True
    config_schema = [
        {"key": "max_pages", "label": "Pages to fetch", "type": "number", "required": False, "placeholder": "1", "help": "Number of API pages (1–5) to scan per sync.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        try:
            max_pages = max(1, min(5, int(config.get("max_pages") or 1)))
        except (TypeError, ValueError):
            max_pages = 1
        if ctx and ctx.get("test"):
            max_pages = 1

        jobs: List[NormalizedJob] = []
        for page in range(1, max_pages + 1):
            data = http.get_json(API_URL, params={"page": page} if page > 1 else None)
            items = data.get("data") if isinstance(data, dict) else []
            if not isinstance(items, list) or not items:
                break
            for item in items:
                if not isinstance(item, dict):
                    continue
                title = str(item.get("title") or "").strip()
                ext_id = str(item.get("slug") or item.get("id") or "").strip()
                url = clean_url(item.get("url"))
                if not title or not ext_id or not url:
                    continue
                desc_text, desc_html = prepare_description(item.get("description"))
                location = str(item.get("location") or ("Remote" if item.get("remote") else "")).strip()
                tags = clean_tags(item.get("tags") or [])
                explicit_remote = bool(item.get("remote")) if "remote" in item else None
                smin, smax, curr = parse_salary(item.get("salary") or desc_text[:500])
                jobs.append(
                    NormalizedJob(
                        external_id=ext_id,
                        title=title,
                        company=str(item.get("company_name") or "").strip(),
                        url=url,
                        apply_url=url,
                        apply_method="external",
                        location=location,
                        remote_type=detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
                        employment_type=normalize_employment_type(item.get("job_types")),
                        seniority=extract_seniority(title, desc_text, tags),
                        salary_min=smin,
                        salary_max=smax,
                        salary_currency=curr,
                        description=desc_text,
                        description_html=desc_html,
                        tags=tags,
                        posted_at=parse_date(item.get("created_at")),
                        raw={"slug": ext_id},
                    )
                )
        return jobs
