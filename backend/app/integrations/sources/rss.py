"""Generic RSS 2.0 and Atom feed adapter (stdlib ElementTree only)."""
from __future__ import annotations

import hashlib
import re
import xml.etree.ElementTree as ET
from typing import Any, Dict, List, Optional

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


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1].lower() if "}" in tag else tag.lower()


def _child_text(el: ET.Element, *names: str) -> str:
    wanted = {n.lower() for n in names}
    for child in el:
        if _local(child.tag) in wanted and child.text:
            return child.text.strip()
    return ""


def _child_texts(el: ET.Element, *names: str) -> List[str]:
    wanted = {n.lower() for n in names}
    out: List[str] = []
    for child in el:
        if _local(child.tag) in wanted:
            txt = (child.text or child.attrib.get("term") or "").strip()
            if txt:
                out.append(txt)
    return out


def _atom_link(el: ET.Element) -> str:
    fallback = ""
    for child in el:
        if _local(child.tag) != "link":
            continue
        href = (child.attrib.get("href") or child.text or "").strip()
        if not href:
            continue
        rel = (child.attrib.get("rel") or "alternate").lower()
        if rel == "alternate":
            return clean_url(href)
        if not fallback:
            fallback = clean_url(href)
    return fallback


def _split_company_title(raw_title: str) -> tuple[str, str]:
    title = raw_title.strip()
    # Common RSS job formats: "Acme: Senior Engineer" or "Senior Engineer at Acme"
    if ": " in title:
        left, right = title.split(": ", 1)
        if 1 <= len(left) <= 60 and len(right) >= 4:
            return left.strip(), right.strip()
    m = re.match(r"^(.+?)\s+(?:at|@)\s+([^()]+)$", title, re.I)
    if m and 2 <= len(m.group(2).strip()) <= 60:
        return m.group(2).strip(), m.group(1).strip()
    return "", title


def parse_feed_xml(xml_text: str, feed_url: str = "", *, split_company: bool = True) -> List[NormalizedJob]:
    """Parse RSS 2.0 or Atom 1.0 XML into NormalizedJob objects."""
    if not xml_text or not xml_text.strip():
        return []
    cleaned = xml_text.lstrip("\ufeff \t\r\n")
    root = ET.fromstring(cleaned)
    root_name = _local(root.tag)
    jobs: List[NormalizedJob] = []

    if root_name == "feed":
        # Atom 1.0
        for entry in root:
            if _local(entry.tag) != "entry":
                continue
            raw_title = _child_text(entry, "title")
            url = _atom_link(entry)
            if not raw_title or not url:
                continue
            company, title = _split_company_title(raw_title) if split_company else ("", raw_title)
            if not company:
                for author in entry:
                    if _local(author.tag) == "author":
                        company = _child_text(author, "name")
                        if company:
                            break
            raw_desc = _child_text(entry, "content", "summary")
            desc_text, desc_html = prepare_description(raw_desc)
            ext_id = _child_text(entry, "id") or hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
            location = _child_text(entry, "region", "location")
            tags = clean_tags(_child_texts(entry, "category"))
            posted = parse_date(_child_text(entry, "published", "updated"))
            smin, smax, curr = parse_salary(f"{raw_title} {desc_text[:600]}")
            jobs.append(
                NormalizedJob(
                    external_id=ext_id[:200],
                    title=title,
                    company=company,
                    url=url,
                    apply_url=url,
                    apply_method="external",
                    location=location,
                    remote_type=detect_remote_type(location, title, desc_text),
                    employment_type=normalize_employment_type(_child_text(entry, "type", "job_type")),
                    seniority=extract_seniority(title, desc_text, tags),
                    salary_min=smin,
                    salary_max=smax,
                    salary_currency=curr,
                    description=desc_text,
                    description_html=desc_html,
                    tags=tags,
                    posted_at=posted,
                    raw={"feed_url": feed_url},
                )
            )
        return jobs

    # RSS 2.0 (or RDF)
    items: List[ET.Element] = []
    for elem in root.iter():
        if _local(elem.tag) == "item":
            items.append(elem)
    for item in items:
        raw_title = _child_text(item, "title")
        url = clean_url(_child_text(item, "link")) or clean_url(_child_text(item, "guid"))
        if not raw_title or not url:
            continue
        company = _child_text(item, "company", "creator")
        title = raw_title
        if not company and split_company:
            company, title = _split_company_title(raw_title)
        raw_desc = _child_text(item, "encoded", "description", "summary")
        desc_text, desc_html = prepare_description(raw_desc)
        ext_id = _child_text(item, "guid") or hashlib.sha256(url.encode("utf-8")).hexdigest()[:24]
        location = _child_text(item, "region", "location", "city")
        cats = _child_texts(item, "category")
        tags = clean_tags(cats)
        posted = parse_date(_child_text(item, "pubdate", "date", "updated"))
        emp_type = normalize_employment_type(_child_text(item, "type", "employmenttype"))
        smin, smax, curr = parse_salary(f"{raw_title} {desc_text[:600]}")
        logo = ""
        for child in item:
            if _local(child.tag) in ("content", "enclosure", "thumbnail"):
                candidate = clean_url(child.attrib.get("url"))
                if candidate and any(candidate.lower().split("?")[0].endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".svg")):
                    logo = candidate
                    break
        jobs.append(
            NormalizedJob(
                external_id=ext_id[:200],
                title=title,
                company=company,
                company_logo=logo,
                url=url,
                apply_url=url,
                apply_method="external",
                location=location,
                remote_type=detect_remote_type(location, title, desc_text),
                employment_type=emp_type,
                seniority=extract_seniority(title, desc_text, tags),
                salary_min=smin,
                salary_max=smax,
                salary_currency=curr,
                description=desc_text,
                description_html=desc_html,
                tags=tags,
                posted_at=posted,
                raw={"feed_url": feed_url},
            )
        )
    return jobs


class RSSAdapter(SourceAdapter):
    key = "rss"
    name = "Custom RSS / Atom"
    kind = "feed"
    description = "Subscribe to any public RSS 2.0 or Atom job board feed."
    website = ""
    compliance = "Reads only user-supplied public RSS/Atom syndication feeds."
    supports_discovery = True
    supports_apply = False
    requires_config = True
    default_enabled = False
    config_schema = [
        {"key": "urls", "label": "Feed URLs", "type": "list", "required": True, "placeholder": "https://example.com/jobs.rss", "help": "One RSS 2.0 or Atom feed URL per line or comma-separated.", "secret": False},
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
            raise ValueError("Add at least one valid RSS or Atom feed URL.")
        jobs: List[NormalizedJob] = []
        last_err: Optional[Exception] = None
        for feed_url in urls[:20]:
            try:
                xml_text = http.get_text(feed_url)
                jobs.extend(parse_feed_xml(xml_text, feed_url))
            except Exception as exc:  # noqa: BLE001
                last_err = exc
        if not jobs and last_err is not None:
            raise last_err
        return jobs
