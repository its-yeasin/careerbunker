"""Remotive public API adapter."""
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

API_URL = "https://remotive.com/api/remote-jobs"


class RemotiveAdapter(SourceAdapter):
    key = "remotive"
    name = "Remotive"
    kind = "api"
    description = "Public API for vetted remote tech, software, product, and support roles."
    website = "https://remotive.com"
    compliance = "Official public API (rate-friendly, shared cache). Preserves original Remotive attribution links."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = True
    config_schema = [
        {"key": "category", "label": "Category", "type": "text", "required": False, "placeholder": "software-dev", "help": "Optional Remotive category slug (e.g. software-dev, product, design, devops).", "secret": False},
        {"key": "search", "label": "Search term", "type": "text", "required": False, "placeholder": "python", "help": "Optional keyword query.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        params: Dict[str, Any] = {}
        if config.get("category"):
            params["category"] = str(config["category"]).strip()
        if config.get("search"):
            params["search"] = str(config["search"]).strip()
        data = http.get_json(API_URL, params=params or None)
        items = data.get("jobs") if isinstance(data, dict) else []
        if not isinstance(items, list):
            return []
        jobs: List[NormalizedJob] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            ext_id = str(item.get("id") or "").strip()
            url = clean_url(item.get("url"))
            if not title or not ext_id or not url:
                continue
            desc_text, desc_html = prepare_description(item.get("description"))
            location = str(item.get("candidate_required_location") or "Remote").strip() or "Remote"
            tags = clean_tags([item.get("category")] + list(item.get("tags") or []))
            smin, smax, curr = parse_salary(item.get("salary"))
            jobs.append(
                NormalizedJob(
                    external_id=ext_id,
                    title=title,
                    company=str(item.get("company_name") or "").strip(),
                    company_logo=clean_url(item.get("company_logo") or item.get("company_logo_url")),
                    url=url,
                    apply_url=url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text, explicit_remote=True),
                    employment_type=normalize_employment_type(item.get("job_type")),
                    seniority=extract_seniority(title, desc_text, tags),
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=parse_date(item.get("publication_date")),
                    raw={"id": ext_id, "category": item.get("category")},
                )
            )
        return jobs
