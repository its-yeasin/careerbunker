"""Greenhouse public Job Board API adapter."""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional
from urllib.parse import parse_qs, urlparse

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

BOARD_API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs"
JOB_API = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{job_id}"


def extract_board_token(value: str) -> str:
    s = (value or "").strip()
    if not s:
        return ""
    if s.startswith(("http://", "https://")):
        parsed = urlparse(s)
        parts = [p for p in parsed.path.split("/") if p]
        if parts:
            return parts[0]
        qs = parse_qs(parsed.query)
        if qs.get("for"):
            return qs["for"][0]
    m = re.search(r"greenhouse\.io/([^/?#]+)", s, re.I)
    if m:
        return m.group(1)
    return s.strip("/")


def parse_greenhouse_url(url: str) -> Optional[tuple[str, str]]:
    """Return ``(board_token, job_id)`` if ``url`` points to a Greenhouse posting."""
    parsed = urlparse(url or "")
    host = (parsed.hostname or "").lower()
    if "greenhouse.io" not in host:
        return None
    parts = [p for p in parsed.path.split("/") if p]
    if len(parts) >= 3 and parts[1] == "jobs" and parts[2].isdigit():
        return parts[0], parts[2]
    qs = parse_qs(parsed.query)
    if qs.get("gh_jid") and parts:
        return parts[0], qs["gh_jid"][0]
    return None


def _normalize_item(item: Dict[str, Any], token: str) -> Optional[NormalizedJob]:
    title = str(item.get("title") or "").strip()
    ext_id = str(item.get("id") or "").strip()
    if not title or not ext_id:
        return None
    url = clean_url(item.get("absolute_url")) or f"https://boards.greenhouse.io/{token}/jobs/{ext_id}"
    loc_obj = item.get("location") or {}
    location = str(loc_obj.get("name") if isinstance(loc_obj, dict) else loc_obj or "").strip()
    desc_text, desc_html = prepare_description(item.get("content"))
    depts = [d.get("name") for d in (item.get("departments") or []) if isinstance(d, dict) and d.get("name")]
    offices = [o.get("name") for o in (item.get("offices") or []) if isinstance(o, dict) and o.get("name")]
    tags = clean_tags(depts + offices)
    company = str(item.get("company_name") or token.replace("-", " ").replace("_", " ").title()).strip()
    smin, smax, curr = parse_salary(desc_text[:1200])
    # Extract pay_input_ranges if present
    pay_ranges = item.get("pay_input_ranges") or []
    if not smin and isinstance(pay_ranges, list) and pay_ranges:
        pr = pay_ranges[0] if isinstance(pay_ranges[0], dict) else {}
        smin, smax, curr = parse_salary(pr.get("min_cents", 0) / 100 if pr.get("min_cents") else None, pr.get("max_cents", 0) / 100 if pr.get("max_cents") else None, pr.get("currency_type"))
    return NormalizedJob(
        external_id=f"{token}:{ext_id}",
        title=title,
        company=company,
        company_url=f"https://boards.greenhouse.io/{token}",
        url=url,
        apply_url=url,
        apply_method="ats",
        location=location,
        remote_type=detect_remote_type(location, title, desc_text),
        employment_type=normalize_employment_type(item.get("employment_type") or desc_text[:400]),
        seniority=extract_seniority(title, desc_text, tags),
        salary_min=smin,
        salary_max=smax,
        salary_currency=curr,
        description=desc_text,
        description_html=desc_html,
        tags=tags,
        posted_at=parse_date(item.get("updated_at") or item.get("first_published")),
        raw={"board": token, "job_id": ext_id},
        source="greenhouse",
    )


def fetch_board(token: str) -> List[NormalizedJob]:
    token = extract_board_token(token)
    if not token:
        return []
    data = http.get_json(BOARD_API.format(token=token), params={"content": "true"})
    items = data.get("jobs") if isinstance(data, dict) else []
    if not isinstance(items, list):
        return []
    out: List[NormalizedJob] = []
    for item in items:
        if isinstance(item, dict):
            nj = _normalize_item(item, token)
            if nj:
                out.append(nj)
    return out


def fetch_single_job(token: str, job_id: str) -> Optional[NormalizedJob]:
    token = extract_board_token(token)
    if not token or not job_id:
        return None
    data = http.get_json(JOB_API.format(token=token, job_id=job_id), params={"questions": "false"})
    if not isinstance(data, dict):
        return None
    return _normalize_item(data, token)


class GreenhouseAdapter(SourceAdapter):
    key = "greenhouse"
    name = "Greenhouse"
    kind = "ats"
    description = "Monitor public Greenhouse job boards directly from companies you target."
    website = "https://www.greenhouse.com"
    compliance = "Uses Greenhouse's official public Job Board API (boards-api.greenhouse.io)."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "boards", "label": "Board tokens or URLs", "type": "list", "required": True, "placeholder": "stripe, figma, vercel", "help": "Company slugs from boards.greenhouse.io/<token> (comma or newline separated).", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        boards = [extract_board_token(b) for b in parse_list_config(config.get("boards"))]
        boards = [b for b in boards if b]
        if not boards:
            raise ValueError("Add at least one Greenhouse board token (e.g. stripe).")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for token in boards[:25]:
            try:
                jobs.extend(fetch_board(token))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
