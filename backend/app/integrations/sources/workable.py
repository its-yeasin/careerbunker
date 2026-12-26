"""Workable public job board API adapter."""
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
    prepare_description,
)

V3_API = "https://apply.workable.com/api/v3/accounts/{slug}/jobs"
WIDGET_API = "https://apply.workable.com/api/v1/widget/accounts/{slug}"


def _extract_slug(value: str) -> str:
    s = (value or "").strip()
    if s.startswith(("http://", "https://")):
        parts = [p for p in urlparse(s).path.split("/") if p]
        if parts:
            return parts[0]
    m = re.search(r"workable\.com/([^/?#]+)", s, re.I)
    if m:
        return m.group(1)
    return s.strip("/")


class WorkableAdapter(SourceAdapter):
    key = "workable"
    name = "Workable"
    kind = "ats"
    description = "Pull open positions from companies using Workable public career portals."
    website = "https://www.workable.com"
    compliance = "Uses Workable's public career-site job listing endpoints."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "accounts", "label": "Account slugs or URLs", "type": "list", "required": True, "placeholder": "acme-labs, example-co", "help": "Company slugs from apply.workable.com/<slug>.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        accounts = [_extract_slug(a) for a in parse_list_config(config.get("accounts"))]
        accounts = [a for a in accounts if a]
        if not accounts:
            raise ValueError("Add at least one Workable account slug.")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for slug in accounts[:25]:
            try:
                try:
                    data = http.post_json(
                        V3_API.format(slug=slug),
                        {"query": "", "location": [], "department": [], "worktype": [], "remote": []},
                    )
                except http.HttpError as exc:
                    if exc.status in (404, 405):
                        data = http.get_json(WIDGET_API.format(slug=slug))
                    else:
                        raise
                items = (data.get("results") or data.get("jobs")) if isinstance(data, dict) else []
                if not isinstance(items, list):
                    continue
                company_default = str(data.get("name") or slug.replace("-", " ").title()).strip() if isinstance(data, dict) else slug.title()
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    shortcode = str(item.get("shortcode") or item.get("id") or "").strip()
                    title = str(item.get("title") or "").strip()
                    if not shortcode or not title:
                        continue
                    url = clean_url(item.get("url")) or f"https://apply.workable.com/{slug}/j/{shortcode}/"
                    loc_obj = item.get("location")
                    if isinstance(loc_obj, dict):
                        location = ", ".join(str(x) for x in (loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")) if x)
                    else:
                        location = str(loc_obj or ", ".join(str(x) for x in (item.get("city"), item.get("state"), item.get("country")) if x)).strip()
                    explicit_remote = item.get("remote") if isinstance(item.get("remote"), bool) else (True if str(item.get("workplace") or "").lower() == "remote" else None)
                    workplace = str(item.get("workplace") or "").lower()
                    dept = item.get("department")
                    tags = clean_tags((dept if isinstance(dept, list) else [dept]) + [item.get("workplace")])
                    desc_text, desc_html = prepare_description(item.get("description") or item.get("summary"))
                    jobs.append(
                        NormalizedJob(
                            external_id=f"{slug}:{shortcode}",
                            title=title,
                            company=company_default,
                            company_url=f"https://apply.workable.com/{slug}/",
                            url=url,
                            apply_url=url,
                            apply_method="ats",
                            location=location or ("Remote" if explicit_remote else ""),
                            remote_type="hybrid" if workplace == "hybrid" else detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
                            employment_type=normalize_employment_type(item.get("type") or item.get("employment_type")),
                            seniority=extract_seniority(title, desc_text, tags),
                            description=desc_text,
                            description_html=desc_html,
                            tags=tags,
                            posted_at=parse_date(item.get("published") or item.get("published_on") or item.get("created_at")),
                            raw={"account": slug, "shortcode": shortcode},
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
