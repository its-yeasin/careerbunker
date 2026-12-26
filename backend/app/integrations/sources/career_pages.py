"""Company career page adapter using schema.org JobPosting JSON-LD (robots-aware)."""
from __future__ import annotations

import hashlib
import json
import re
from html.parser import HTMLParser
from typing import Any, Dict, List, Optional
from urllib.parse import urljoin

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


class _JsonLdExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self._in_jsonld = False
        self._buf: List[str] = []
        self.blocks: List[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        if tag.lower() == "script":
            amap = {k.lower(): (v or "") for k, v in attrs}
            if "ld+json" in amap.get("type", "").lower():
                self._in_jsonld = True
                self._buf = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() == "script" and self._in_jsonld:
            self._in_jsonld = False
            raw = "".join(self._buf).strip()
            if raw:
                self.blocks.append(raw)
            self._buf = []

    def handle_data(self, data: str) -> None:
        if self._in_jsonld:
            self._buf.append(data)


def _iter_job_postings(node: Any) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    if isinstance(node, list):
        for item in node:
            found.extend(_iter_job_postings(item))
    elif isinstance(node, dict):
        typ = node.get("@type")
        types = typ if isinstance(typ, list) else [typ]
        if any(str(t).lower() == "jobposting" for t in types if t):
            found.append(node)
        if "@graph" in node:
            found.extend(_iter_job_postings(node["@graph"]))
    return found


def _format_location(loc: Any) -> str:
    if not loc:
        return ""
    if isinstance(loc, str):
        return loc.strip()
    if isinstance(loc, list):
        return "; ".join(filter(None, (_format_location(x) for x in loc[:3])))
    if isinstance(loc, dict):
        addr = loc.get("address")
        if isinstance(addr, str):
            return addr.strip()
        if isinstance(addr, dict):
            parts = [
                addr.get("addressLocality"),
                addr.get("addressRegion"),
                addr.get("addressCountry"),
            ]
            # Handle Country object
            cleaned = []
            for p in parts:
                if isinstance(p, dict):
                    p = p.get("name")
                if p:
                    cleaned.append(str(p).strip())
            return ", ".join(cleaned)
        return str(loc.get("name") or "").strip()
    return ""


def _parse_base_salary(sal: Any) -> tuple[Optional[int], Optional[int], Optional[str]]:
    if not isinstance(sal, dict):
        return None, None, None
    currency = sal.get("currency") or "USD"
    val = sal.get("value")
    if isinstance(val, dict):
        period = str(val.get("unitText") or "YEAR").lower()
        return parse_salary(val.get("minValue") or val.get("value"), val.get("maxValue") or val.get("value"), currency, period=period)
    if val is not None:
        return parse_salary(val, currency=currency)
    return None, None, None


def extract_job_postings_from_html(html_text: str, page_url: str) -> List[NormalizedJob]:
    """Parse all schema.org ``JobPosting`` JSON-LD blocks from HTML."""
    parser = _JsonLdExtractor()
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:  # noqa: BLE001
        return []

    jobs: List[NormalizedJob] = []
    for block in parser.blocks:
        try:
            data = json.loads(block)
        except ValueError:
            # Occasionally JSON-LD has raw newlines/control chars.
            try:
                data = json.loads(re.sub(r"[\x00-\x1f]+", " ", block))
            except ValueError:
                continue
        for node in _iter_job_postings(data):
            title = str(node.get("title") or "").strip()
            if not title:
                continue
            raw_url = str(node.get("url") or "").strip()
            url = clean_url(urljoin(page_url, raw_url)) if raw_url else clean_url(page_url)
            if not url:
                continue
            ident = node.get("identifier")
            if isinstance(ident, dict):
                ext_id = str(ident.get("value") or ident.get("name") or "").strip()
            else:
                ext_id = str(ident or "").strip()
            if not ext_id:
                ext_id = hashlib.sha256(f"{url}|{title}".encode("utf-8")).hexdigest()[:24]
            org = node.get("hiringOrganization") or {}
            company = str(org.get("name") if isinstance(org, dict) else org or "").strip()
            company_url = clean_url(org.get("sameAs") if isinstance(org, dict) else "")
            company_logo = clean_url(org.get("logo") if isinstance(org, dict) else "")
            if not company_logo and isinstance(org, dict) and isinstance(org.get("logo"), dict):
                company_logo = clean_url(org["logo"].get("url"))
            location = _format_location(node.get("jobLocation"))
            jlt = str(node.get("jobLocationType") or "").upper()
            explicit_remote = True if "TELECOMMUTE" in jlt else None
            if explicit_remote and not location:
                req = node.get("applicantLocationRequirements")
                location = _format_location(req) or "Remote"
            desc_text, desc_html = prepare_description(node.get("description"))
            smin, smax, curr = _parse_base_salary(node.get("baseSalary"))
            if not smin and not smax:
                smin, smax, curr = parse_salary(desc_text[:1000])
            skills = node.get("skills") or []
            if isinstance(skills, str):
                skills = [s.strip() for s in skills.split(",") if s.strip()]
            tags = clean_tags(list(skills) + ([node.get("industry")] if node.get("industry") else []))
            jobs.append(
                NormalizedJob(
                    external_id=ext_id[:200],
                    title=title,
                    company=company,
                    company_url=company_url,
                    company_logo=company_logo,
                    url=url,
                    apply_url=url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text, explicit_remote=explicit_remote),
                    employment_type=normalize_employment_type(node.get("employmentType")),
                    seniority=extract_seniority(title, desc_text, tags),
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=parse_date(node.get("datePosted")),
                    expires_at=parse_date(node.get("validThrough")),
                    raw={"page_url": page_url, "schema": "JobPosting"},
                )
            )
    return jobs


class CareerPagesAdapter(SourceAdapter):
    key = "career_pages"
    name = "Company Career Pages"
    kind = "crawler"
    description = "Extract structured schema.org JobPosting JSON-LD from public company career pages."
    website = ""
    compliance = "Strictly obeys robots.txt (respect_robots=True) and only parses standard schema.org JobPosting metadata."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "urls", "label": "Career page URLs", "type": "list", "required": True, "placeholder": "https://company.com/careers", "help": "Public career or job posting URLs publishing schema.org JobPosting JSON-LD.", "secret": False},
    ]

    def fetch(
        self,
        config: Dict[str, Any],
        secrets: Dict[str, Any],
        prefs: Optional[Dict[str, Any]] = None,
        ctx: Optional[Dict[str, Any]] = None,
    ) -> List[NormalizedJob]:
        urls = [u for u in parse_list_config(config.get("urls")) if clean_url(u)]
        if not urls:
            raise ValueError("Add at least one valid career page URL.")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for url in urls[:20]:
            try:
                html_text = http.get_text(url, respect_robots=True)
                jobs.extend(extract_job_postings_from_html(html_text, url))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
