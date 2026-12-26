"""Remote OK public JSON API adapter."""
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

API_URL = "https://remoteok.com/api"


class RemoteOKAdapter(SourceAdapter):
    key = "remoteok"
    name = "Remote OK"
    kind = "api"
    description = "Public JSON feed of remote software, product, design, and operations jobs worldwide."
    website = "https://remoteok.com"
    compliance = "Official public API feed. Respects Remote OK attribution and links back to the original listing."
    supports_discovery = True
    supports_apply = False
    requires_config = False
    default_enabled = True
    config_schema = [
        {"key": "tags", "label": "Filter tags", "type": "list", "required": False, "placeholder": "python, react, devops", "help": "Optional tags to narrow results (leave blank for all jobs).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        params: Dict[str, Any] = {}
        tags_filter = config.get("tags") or []
        if isinstance(tags_filter, str):
            tags_filter = [t.strip() for t in tags_filter.split(",") if t.strip()]
        if tags_filter:
            params["tags"] = ",".join(str(t).strip().lower() for t in tags_filter[:5])
        data = http.get_json(API_URL, params=params or None)
        if not isinstance(data, list):
            return []
        jobs: List[NormalizedJob] = []
        for item in data:
            if not isinstance(item, dict):
                continue
            title = str(item.get("position") or item.get("title") or "").strip()
            ext_id = str(item.get("id") or item.get("slug") or "").strip()
            if not title or not ext_id:
                continue  # skips Remote OK's legal notice object at index 0
            url = clean_url(item.get("url") or f"https://remoteok.com/remote-jobs/{item.get('slug') or ext_id}")
            if not url:
                continue
            apply_url = clean_url(item.get("apply_url")) or url
            desc_text, desc_html = prepare_description(item.get("description"))
            location = str(item.get("location") or "Remote").strip() or "Remote"
            tags = clean_tags(item.get("tags") or [])
            smin, smax, curr = parse_salary(item.get("salary_min"), item.get("salary_max"), item.get("salary_currency") or "USD")
            posted = parse_date(item.get("date") or item.get("epoch"))
            jobs.append(
                NormalizedJob(
                    external_id=ext_id,
                    title=title,
                    company=str(item.get("company") or "").strip(),
                    company_logo=clean_url(item.get("company_logo") or item.get("logo")),
                    url=url,
                    apply_url=apply_url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text, explicit_remote=True),
                    employment_type=normalize_employment_type(item.get("employment_type") or "full_time"),
                    seniority=extract_seniority(title, desc_text, tags),
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=posted,
                    raw={"id": ext_id, "slug": item.get("slug")},
                )
            )
        return jobs
