"""SmartRecruiters public Postings API adapter."""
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

POSTINGS_API = "https://api.smartrecruiters.com/v1/companies/{company}/postings"


def _extract_slug(value: str) -> str:
    s = (value or "").strip()
    if s.startswith(("http://", "https://")):
        parts = [p for p in urlparse(s).path.split("/") if p]
        if parts:
            return parts[0]
    m = re.search(r"smartrecruiters\.com/([^/?#]+)", s, re.I)
    if m:
        return m.group(1)
    return s.strip("/")


class SmartRecruitersAdapter(SourceAdapter):
    key = "smartrecruiters"
    name = "SmartRecruiters"
    kind = "ats"
    description = "Fetch public postings directly from companies hosted on SmartRecruiters."
    website = "https://www.smartrecruiters.com"
    compliance = "Uses SmartRecruiters' official public Postings API (api.smartrecruiters.com)."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "companies", "label": "Company identifiers", "type": "list", "required": True, "placeholder": "Square, Visa, BoschGroup", "help": "Company slugs from careers.smartrecruiters.com/<identifier>.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        companies = [_extract_slug(c) for c in parse_list_config(config.get("companies"))]
        companies = [c for c in companies if c]
        if not companies:
            raise ValueError("Add at least one SmartRecruiters company identifier.")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for company_id in companies[:25]:
            try:
                data = http.get_json(POSTINGS_API.format(company=company_id), params={"limit": 50})
                items = data.get("content") if isinstance(data, dict) else []
                if not isinstance(items, list):
                    continue
                for item in items:
                    if not isinstance(item, dict):
                        continue
                    ext_id = str(item.get("id") or "").strip()
                    title = str(item.get("name") or "").strip()
                    if not ext_id or not title:
                        continue
                    comp_obj = item.get("company") or {}
                    company_name = str(comp_obj.get("name") if isinstance(comp_obj, dict) else company_id).strip()
                    loc = item.get("location") or {}
                    if isinstance(loc, dict):
                        loc_parts = [loc.get("city"), loc.get("region"), loc.get("country")]
                        location = ", ".join(str(p).strip() for p in loc_parts if p)
                        explicit_remote = bool(loc.get("remote")) if "remote" in loc else None
                        is_hybrid = bool(loc.get("hybrid"))
                    else:
                        location = str(loc or "")
                        explicit_remote = None
                        is_hybrid = False
                    url = clean_url(item.get("ref"))
                    if not url or "api.smartrecruiters.com" in url:
                        url = f"https://jobs.smartrecruiters.com/{company_id}/{ext_id}"
                    dept = (item.get("department") or {}).get("label") if isinstance(item.get("department"), dict) else None
                    exp_lvl = (item.get("experienceLevel") or {}).get("label") if isinstance(item.get("experienceLevel"), dict) else None
                    emp = (item.get("typeOfEmployment") or {}).get("label") if isinstance(item.get("typeOfEmployment"), dict) else None
                    tags = clean_tags([dept, exp_lvl, (item.get("function") or {}).get("label") if isinstance(item.get("function"), dict) else None])
                    desc_text, desc_html = prepare_description(item.get("jobAd", {}).get("sections", {}).get("jobDescription", {}).get("text") if isinstance(item.get("jobAd"), dict) else "")
                    jobs.append(
                        NormalizedJob(
                            external_id=f"{company_id}:{ext_id}",
                            title=title,
                            company=company_name,
                            url=url,
                            apply_url=url,
                            apply_method="ats",
                            location=location,
                            remote_type="hybrid" if is_hybrid else detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
                            employment_type=normalize_employment_type(emp),
                            seniority=extract_seniority(f"{exp_lvl or ''} {title}", desc_text, tags),
                            description=desc_text,
                            description_html=desc_html,
                            tags=tags,
                            posted_at=parse_date(item.get("releasedDate")),
                            raw={"company_id": company_id, "posting_id": ext_id},
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
